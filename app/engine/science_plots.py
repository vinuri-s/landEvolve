"""Scientific / geomorphic analysis plots (plus a small drainage-refresh helper).

These complement the difference map and timeline. Grid-based plots (drainage
network) must be generated while the live landlab grid is available in the
runner, because they depend on the drainage network rather than the saved
rasters; `refresh_drainage` re-routes that network on the final topography so
they reflect the final landscape. Array-based plots (sediment flux) only
need the elevation arrays.

Every function is defensive: if the required fields/structure are missing for a
given landscape or component selection, it logs and returns None instead of
raising, so a partial result set never breaks a simulation run.
"""

import os
from functools import partial

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from scipy import ndimage

from app.core.constants import SimulationDefaults
from app.core.logging.manager import LogManager
from app.engine.io import save_geotiff, symmetric_limit, titled
from app.engine.map_axes import apply_map_axes, draw_hillshade

logger = LogManager.get_logger("engine")

# Analysis plots use a slightly smaller title than the maps in io.py.
_titled = partial(titled, fontsize=13, sub_fontsize=9)


def _dilate_mask(mask):
    """8-connected 1-cell dilation of a boolean 2D mask (grows it by one ring
    of neighbors). Used to expand a boundary mask to also cover the cells
    touching it, without pulling in scipy for a single grow-by-one op."""
    out = mask.copy()
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    out[1:, 1:] |= mask[:-1, :-1]
    out[1:, :-1] |= mask[:-1, 1:]
    out[:-1, 1:] |= mask[1:, :-1]
    out[:-1, :-1] |= mask[1:, 1:]
    return out


# -----------------------------------------------------------------------------
# Array-based plots (no grid required)
# -----------------------------------------------------------------------------
def plot_sediment_flux(snapshots, times, cell_area, output_path, uplift_removed=False):
    """Cumulative eroded vs. deposited vs. net-change volume through time.
    Reveals whether the system is transient or approaching equilibrium.
    `uplift_removed` only changes the caption (the snapshots are already
    uplift-corrected by the caller when tectonics ran)."""
    try:
        if not snapshots or not times:
            return None

        eroded, deposited = [], []
        for snap in snapshots:
            a = np.asarray(snap, dtype=float)
            a = a[~np.isnan(a)]
            eroded.append(float(-np.sum(a[a < 0]) * cell_area))   # positive volume
            deposited.append(float(np.sum(a[a > 0]) * cell_area))
        # What isn't laid down again inside the area has left it through the
        # outlet / open edges: the load passed on to whatever lies downstream.
        washed_out = [e - d for e, d in zip(eroded, deposited)]

        # Plain units instead of matplotlib's "1e8" offset: million m³ for a
        # basin, thousand m³ for a small area, m³ otherwise.
        peak = max(max(eroded, default=0.0), max(deposited, default=0.0))
        scale, unit = ((1e6, "million m³") if peak >= 1e6
                       else (1e3, "thousand m³") if peak >= 1e3 else (1.0, "m³"))
        eroded = [v / scale for v in eroded]
        deposited = [v / scale for v in deposited]
        washed_out = [v / scale for v in washed_out]

        fig, ax = plt.subplots(figsize=(10, 6))
        ax.plot(times, eroded, label="Material removed (eroded)", color="#b2182b", lw=2)
        ax.plot(times, deposited, label="Material laid down (deposited)", color="#2166ac", lw=2)
        ax.plot(times, washed_out, label="Washed out of the area (removed − laid down)",
                color="#000000", lw=1.8, ls="--")
        ax.axhline(0, color="#999999", lw=0.8)
        ax.set_xlabel("Years since the start")
        ax.set_ylabel(f"Volume ({unit})")
        _titled(ax, "Sediment Budget Over Time",
                "Material removed, laid down again, and washed out downstream since the start"
                + (" — tectonic uplift removed" if uplift_removed else ""))
        ax.legend()
        ax.grid(alpha=0.3)
        plt.tight_layout()
        plt.savefig(output_path)
        plt.close()
        return output_path
    except Exception as e:
        logger.error(f"Sediment flux plot failed: {e}", exc_info=True)
        return None


# -----------------------------------------------------------------------------
# Grid-based plots (need the live landlab grid + drainage network)
# -----------------------------------------------------------------------------
def refresh_drainage(grid, flow_director="FlowDirectorSteepest"):
    """Re-route flow on the *current* grid topography so drainage_area and the
    receiver network reflect the final landscape, independent of whatever
    transient state the simulation loop left behind.

    Mirrors the simulation loop's routing: the SAME flow_director the run was
    actually configured with (the caller must pass this through -- it
    defaults to FlowDirectorSteepest/D4 only because that's what Landlab's
    FlowAccumulator uses when no flow_director was configured) plus a Barnes priority-flood
    pass (LakeMapperBarnes) that reroutes flow across internal depressions,
    so the drainage-based plots aren't distorted by pits even when the input
    DEM wasn't hydrologically filled. Passing a *different* flow_director
    than the run actually used would re-route the final network with a
    different algorithm than the one that actually drove the erosion,
    producing a plot that doesn't match what really happened. The depression
    fill is written to a scratch surface, never to `topographic__elevation`.

    NOTE: the depression rerouting (`reaccumulate_flow=True`) recurses
    through Landlab's Braun & Willett stack-building algorithm with no depth
    guard, and can crash the whole process (native stack overflow, not a
    catchable Python exception) on a large/complex drainage network -- the
    `except Exception` below can't protect against that. Mitigated by a
    larger native stack on the simulation's background thread (see
    ``app/ui/workers.py``).
    Returns True on success, False if routing isn't applicable.
    """
    try:
        from landlab.components import FlowAccumulator, LakeMapperBarnes
        if "topographic__elevation" not in grid.at_node:
            return False
        FlowAccumulator(grid, flow_director=flow_director).run_one_step()
        if "_depression_fill__surface" not in grid.at_node:
            grid.add_zeros("_depression_fill__surface", at="node")
        method = "D8" if "d8" in flow_director.lower() else "Steepest"
        LakeMapperBarnes(
            grid,
            method=method,
            surface="topographic__elevation",
            fill_surface="_depression_fill__surface",
            fill_flat=False,
            redirect_flow_steepest_descent=True,
            reaccumulate_flow=True,
            ignore_overfill=True,
        ).run_one_step()
        return True
    except Exception as e:
        logger.error(f"Drainage refresh failed: {e}", exc_info=True)
        return False




def plot_drainage_network(grid, output_path, channel_percentile=98.0, reference_tif=None):
    """Map of log(drainage area) — draws the river network: bright threads
    where flow concentrates, blank hillslopes between. Needs a routed
    drainage_area field (call refresh_drainage first).

    Cells below `channel_percentile` of the domain's own drainage-area
    distribution are masked out (not colored), rather than shown on a
    continuous scale down to single-cell area. This isn't just cosmetic:
    single-direction flow routers (D4/D8) resolve ties on flat or gently
    sloping ground somewhat arbitrarily, which shows up as directional
    streaking/hachuring across the *hillslope* cells specifically -- masking
    them out removes that routing-tie noise and leaves the actual channel
    network, which is what this plot is for. This is the same
    area-threshold channel-extraction technique standard in geomorphology
    (a real channel is exactly "a cell whose drainage area exceeds some
    threshold"), not an arbitrary cosmetic cutoff.

    Nodes immediately adjacent to the closed/no-data boundary get the same
    treatment for a different reason: the flow router can resolve directions
    right at the domain edge inconsistently, giving that single-cell fringe
    an artificially inflated drainage area that has nothing to do with a real
    channel (verified on a real run: this ring alone accounted for roughly
    half the cells that would otherwise rank in the top 2% by area) -- left
    in, it reads as long fake "channels" hugging the domain perimeter and
    crowds out the real, smaller interior network. So that ring is excluded
    the same way the boundary itself already was.

    After thresholding, the surviving cells also get a shape-based cleanup:
    on this D4/D8-routed raster, a real channel is at most ~1-2 cells wide by
    construction (each cell has exactly one downstream receiver), so any
    patch of above-threshold cells that's wide enough to contain a 3x3 block
    can't be a channel -- it's a flat/tied patch that happened to cross the
    area threshold together. Morphological opening isolates exactly those
    wide interiors so they can be subtracted out, and what's left of any
    remaining speckle (<4 connected cells) is dropped too, leaving the
    genuinely thin, connected channel network.

    If reference_tif is supplied, the full (untrimmed, un-logged) drainage-
    area field is also saved as a GeoTIFF alongside the PNG, for GIS use.
    """
    try:
        if "drainage_area" not in grid.at_node:
            logger.info("Drainage network skipped: no drainage_area field.")
            return None

        area = np.asarray(grid.at_node["drainage_area"], dtype=float).reshape(grid.shape)

        if reference_tif is not None:
            tif_path = os.path.splitext(output_path)[0] + ".tif"
            save_geotiff(tif_path, area, reference_tif)

        # log scale so channels of all sizes are visible; +cell_area avoids log(0).
        cell_area = float(grid.dx) * float(grid.dy)
        logarea = np.log10(area + cell_area)

        # Blank out boundary nodes (closed perimeter) and the ring of cells
        # touching them (see docstring), so neither dominates the "channel"
        # selection below.
        # np.array(..., copy=True) strips Landlab's status_at_node subclass
        # (which ties __setitem__ back to the live grid) down to a plain
        # ndarray -- _dilate_mask mutates in place and would otherwise crash
        # trying to update grid state through a reshaped view of it.
        boundary = np.array(grid.status_at_node != grid.BC_NODE_IS_CORE).reshape(grid.shape)
        boundary_ring = _dilate_mask(boundary)
        logarea[boundary_ring] = np.nan  # logarea is a fresh float64 array

        finite = logarea[np.isfinite(logarea)]
        if finite.size:
            threshold = float(np.percentile(finite, channel_percentile))
            channel_mask = np.isfinite(logarea) & (logarea >= threshold)

            # Shape-based cleanup (see docstring): strip wide/blobby interiors,
            # then drop leftover tiny speckle, so only thin connected channel
            # segments remain.
            struct = np.ones((3, 3), dtype=bool)
            blobby = ndimage.binary_opening(channel_mask, structure=struct)
            channel_mask &= ~blobby

            labeled, n_labels = ndimage.label(channel_mask, structure=struct)
            if n_labels:
                sizes = ndimage.sum(channel_mask, labeled, index=np.arange(1, n_labels + 1))
                small_labels = np.nonzero(sizes < 4)[0] + 1
                channel_mask &= ~np.isin(labeled, small_labels)

            logarea[~channel_mask] = np.nan

            # Thicken the biggest rivers (top 30% of channel cells by area)
            # by one cell, so the main stem reads at a glance instead of
            # being a 1-pixel thread like every small tributary.
            big_vals = logarea[channel_mask]
            if big_vals.size:
                big_cut = float(np.percentile(big_vals, 70))
                big = np.where(channel_mask & (logarea >= big_cut), logarea, -np.inf)
                cross = ndimage.generate_binary_structure(2, 1)
                widened = ndimage.grey_dilation(big, footprint=cross)
                add = ~channel_mask & np.isfinite(widened) & ~boundary_ring
                logarea[add] = widened[add]

        fig, ax = plt.subplots(figsize=(12, 8))
        # Pale relief so the streams, not the shading, carry the map.
        draw_hillshade(ax, grid.at_node["topographic__elevation"], grid.shape, light=True)
        # Mid to dark blues only: the palest blues would vanish on the
        # light background.
        blues = plt.get_cmap("Blues")
        cmap = LinearSegmentedColormap.from_list("streams", blues(np.linspace(0.45, 1.0, 256)))
        cmap.set_bad(alpha=0.0)  # let the hillshade underlay show through off-channel
        im = ax.imshow(logarea, cmap=cmap, interpolation="nearest")
        fig.colorbar(im, ax=ax, label="Upstream area draining here, log₁₀(m²) — darker, thicker = bigger stream")
        _titled(ax, "Drainage Network",
                "Where water gathers into streams and rivers at the end of the run "
                f"(top {100 - channel_percentile:g}% of cells by upstream area)")
        apply_map_axes(ax, grid.shape, (float(grid.dx), float(grid.dy)))
        plt.tight_layout()
        plt.savefig(output_path)
        plt.close()
        return output_path
    except Exception as e:
        logger.error(f"Drainage network plot failed: {e}", exc_info=True)
        return None


def _detect_change_events(snapshots, times, shape, threshold, mask=None):
    """Find the first and biggest geomorphic-change events in the snapshots.

    snapshots: list of Δz arrays (elevation - initial), one per time. The first
               is the all-zero baseline.
    mask: optional boolean array (any shape with the grid's size); cells
          outside it are ignored, as if they were NaN.
    Returns ``(first, biggest)`` dicts (each: time, row, col, value) in full-grid
    pixel space, or ``(None, None)`` if nothing crosses the threshold.

    Works one snapshot at a time (no stacked copy of the whole run), so memory
    stays at a few grids however many snapshots there are.
    """
    if not snapshots or len(snapshots) < 2:
        return None, None

    keep = None if mask is None else np.asarray(mask, dtype=bool).reshape(shape)

    def frame(f):
        """(raw Δz, |Δz| with NaN/outside-mask as 0) for snapshot f."""
        raw = np.asarray(snapshots[f], dtype=float).reshape(shape)
        if keep is not None:
            raw = np.where(keep, raw, np.nan)
        return raw, np.abs(np.nan_to_num(raw, nan=0.0))

    threshold = max(float(threshold), 0.0)

    first = None
    _, prev_abs = frame(0)
    for f in range(1, len(snapshots)):
        raw, cur_abs = frame(f)
        crossed = cur_abs >= threshold if threshold > 0 else cur_abs > 0
        if np.any(crossed):
            masked = np.where(crossed, cur_abs, -np.inf)
            r, c = np.unravel_index(int(np.argmax(masked)), masked.shape)
            v_now, v_prev = cur_abs[r, c], prev_abs[r, c]
            # frac clamped to [0, 1] so a near-duplicate v_now/v_prev (float
            # rounding) can't extrapolate cross_t outside [times[f-1], times[f]].
            if threshold > 0 and v_now != v_prev:
                frac = (threshold - v_prev) / (v_now - v_prev)
                frac = min(max(frac, 0.0), 1.0)
                cross_t = times[f - 1] + frac * (times[f] - times[f - 1])
            else:
                cross_t = times[f]
            first = {"time": float(max(cross_t, 0.0)), "row": int(r), "col": int(c),
                     "value": float(raw[r, c])}
            break
        prev_abs = cur_abs

    if first is None:
        return None, None

    final_raw, final_abs = frame(len(snapshots) - 1)
    r, c = np.unravel_index(int(np.argmax(final_abs)), final_abs.shape)
    begin_t = times[-1]
    for f in range(1, len(snapshots)):
        v = float(np.asarray(snapshots[f]).reshape(shape)[r, c])
        if keep is not None and not keep[r, c]:
            v = 0.0
        if abs(np.nan_to_num(v, nan=0.0)) >= threshold:
            begin_t = times[f]
            break
    biggest = {"time": float(begin_t), "row": int(r), "col": int(c),
               "value": float(final_raw[r, c])}
    return first, biggest


def plot_change_events_map(snapshots, times, shape, output_path,
                           input_tiff=None,
                           change_threshold=SimulationDefaults.FIRST_EFFECT_THRESHOLD,
                           uplift_removed=False, elevation=None, cell_size=None):
    """Static map of cumulative erosion/deposition with the *first* and *biggest*
    elevation-change events marked. Annotates each with when it happened, the
    change magnitude, and its location (easting/northing if the input GeoTIFF is
    georeferenced, otherwise grid row/col).

    elevation: optional terrain (e.g. final elevation) drawn as a shaded-
    relief underlay beneath the semi-transparent change map, same treatment
    as the Difference Map."""
    try:
        first, biggest = _detect_change_events(snapshots, times, shape, change_threshold)
        if first is None:
            logger.info("Change-events map skipped: no change crossed the threshold.")
            return None

        final = np.asarray(snapshots[-1], dtype=float).reshape(shape)

        # Resolve pixel (row, col) -> world (easting, northing) + CRS label.
        to_world, crs_label = None, None
        if input_tiff and os.path.exists(input_tiff):
            try:
                import rasterio
                with rasterio.open(input_tiff) as src:
                    transform, crs = src.transform, src.crs
                if transform is not None and not transform.is_identity:
                    if crs is not None:
                        epsg = crs.to_epsg()
                        if epsg:
                            crs_label = f"EPSG:{epsg}"
                        else:
                            # Some GeoTIFFs (e.g. ArcGIS-style ESRI WKT) don't
                            # cleanly match to_epsg()'s exact-match lookup even
                            # though they're a standard registered CRS;
                            # to_authority() uses a more lenient match and
                            # often still succeeds here.
                            authority = crs.to_authority()
                            if authority:
                                crs_label = f"{authority[0]}:{authority[1]}"
                            else:
                                # Last resort: never dump the raw WKT/PROJ
                                # definition here -- it can run to hundreds of
                                # characters (this is what previously produced
                                # a caption overflowing off the whole figure)
                                # and isn't meaningful to a reader anyway.
                                raw = (crs.to_string() or "").strip()
                                crs_label = (raw[:24] + "…") if len(raw) > 24 else (raw or None)

                    def to_world(row, col):
                        e, n = transform * (col + 0.5, row + 0.5)
                        return float(e), float(n)
            except Exception as e:  # fall back to row/col labels
                logger.warning(f"Change-events map: could not read coordinates from "
                               f"{input_tiff} ({e}); labelling by grid row/col.")
                to_world, crs_label = None, None

        def location(ev):
            if to_world is not None:
                e, n = to_world(ev["row"], ev["col"])
                return f"E {e:,.0f}, N {n:,.0f}"
            return f"row {ev['row']}, col {ev['col']}"

        scale = symmetric_limit(final)

        fig, ax = plt.subplots(figsize=(12, 8))
        draped = elevation is not None
        if draped:
            draw_hillshade(ax, elevation, shape)
        im = ax.imshow(final, cmap="RdBu", vmin=-scale, vmax=scale,
                       alpha=0.6 if draped else 1.0)
        fig.colorbar(im, ax=ax, label="Change in ground height (m)  —  red: lowered, blue: raised")

        # First change (cyan circle) and biggest change (gold star). No inline
        # text labels on the map itself -- the legend below (outside the map)
        # already names the two symbols, and the caption gives the full
        # time/magnitude/location detail for each.
        ax.scatter([first["col"]], [first["row"]], s=240, facecolors="none",
                   edgecolors="#00b8d4", linewidths=2.5, zorder=5, label="First change")
        ax.scatter([biggest["col"]], [biggest["row"]], s=300, marker="*",
                   facecolors="#ffd400", edgecolors="#1a1a1a", linewidths=1.5, zorder=6,
                   label="Biggest change")
        # Legend explaining the two marker symbols, placed outside the map
        # itself (below the axes, above the caption) so it never sits on top
        # of the terrain/change data -- only the marker symbols (circle,
        # star) appear inside the diagram, at their actual locations.
        handles, labels = ax.get_legend_handles_labels()
        fig.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.5, 0.095),
                  ncol=2, framealpha=0.9, fontsize=10)

        def verb(ev):
            return "erosion" if ev["value"] < 0 else "deposition"

        crs_note = f"   (coords in {crs_label})" if crs_label else ""
        _titled(ax, "Onset and Peak of Landscape Change",
                "Where the ground first started to change (circle) and where it changed most (star)"
                + (" — tectonic uplift removed" if uplift_removed else ""))
        apply_map_axes(ax, shape, cell_size)
        caption = (
            f"First change: t ≈ {first['time']:.0f} yr, "
            f"Δ {first['value']:+.2f} m ({verb(first)}) @ {location(first)}\n"
            f"Biggest change: began ≈ {biggest['time']:.0f} yr, "
            f"Δ {biggest['value']:+.2f} m ({verb(biggest)}) @ {location(biggest)}"
            f"{crs_note}"
        )
        fig.text(0.5, 0.01, caption, ha="center", va="bottom", fontsize=10)
        fig.subplots_adjust(bottom=0.26)
        plt.savefig(output_path)
        plt.close()
        return output_path
    except Exception as e:
        logger.error(f"Change-events map failed: {e}", exc_info=True)
        return None


def plot_soil_thickness(grid, output_path, reference_tif=None):
    """Map of soil / alluvium thickness (soil__depth) — shows where sediment is
    stored as cover vs. where bedrock is exposed. Only available when a
    soil-tracking component (SPACE / diffuser) ran.

    If reference_tif is supplied, the soil-depth field is also saved as a
    GeoTIFF alongside the PNG, for GIS use."""
    try:
        if "soil__depth" not in grid.at_node:
            logger.info("Soil thickness skipped: no soil__depth field.")
            return None

        # np.array copies, so blanking the boundary never touches the grid field.
        depth = np.array(grid.at_node["soil__depth"], dtype=float).reshape(grid.shape)

        boundary = (grid.status_at_node != grid.BC_NODE_IS_CORE).reshape(grid.shape)
        depth[boundary] = np.nan

        if reference_tif is not None:
            tif_path = os.path.splitext(output_path)[0] + ".tif"
            save_geotiff(tif_path, depth, reference_tif)

        valid = depth[~np.isnan(depth)]
        vmax = float(np.nanpercentile(valid, 99)) if valid.size else 1.0
        if vmax <= 0:
            vmax = 1.0

        fig, ax = plt.subplots(figsize=(12, 8))
        draw_hillshade(ax, grid.at_node["topographic__elevation"], grid.shape)
        cmap = plt.get_cmap("YlOrBr").copy()
        cmap.set_bad(alpha=0.0)
        im = ax.imshow(depth, cmap=cmap, vmin=0, vmax=vmax, alpha=0.75)
        fig.colorbar(im, ax=ax, label="Thickness of loose soil / sediment (m)")
        _titled(ax, "Soil / Alluvium Thickness",
                "How much loose soil and sediment covers the bedrock at the end of the run")
        apply_map_axes(ax, grid.shape, (float(grid.dx), float(grid.dy)))
        plt.tight_layout()
        plt.savefig(output_path)
        plt.close()
        return output_path
    except Exception as e:
        logger.error(f"Soil thickness plot failed: {e}", exc_info=True)
        return None


# -----------------------------------------------------------------------------
# Profiles along the main flow path and across the biggest change
# -----------------------------------------------------------------------------
_MIN_PATH_CELLS = 10


def _single_receivers(grid):
    """The downstream receiver of every node. Runs only use single-direction
    routing (D8 / steepest descent; multi-direction routers are refused
    before a run), so there is exactly one per node."""
    return np.asarray(grid.at_node["flow__receiver_node"]).astype(int)


def main_flow_path(grid, valid=None):
    """Node ids of the main flow path, from its top end down to the outlet.

    The outlet is the drainage end-point (a node that is its own receiver --
    an open boundary or a sink) collecting the largest upstream area; the
    path is traced upstream by always stepping to the donor with the largest
    drainage area. In a valley this follows the river; on a hillslope or a
    small site with no river it follows the main gully / steepest route.
    Returns an empty array if no drainage information is available.
    """
    if "drainage_area" not in grid.at_node or "flow__receiver_node" not in grid.at_node:
        return np.array([], dtype=int)
    n = grid.number_of_nodes
    area = np.asarray(grid.at_node["drainage_area"], dtype=float)
    rec = _single_receivers(grid)
    nodes = np.arange(n)
    open_ = np.asarray(grid.status_at_node) != grid.BC_NODE_IS_CLOSED
    if valid is not None:
        open_ &= np.asarray(valid, dtype=bool)

    ends = nodes[open_ & (rec == nodes)]
    if ends.size == 0:
        ends = nodes[open_]
    if ends.size == 0:
        return np.array([], dtype=int)
    outlet = int(ends[np.argmax(area[ends])])

    # Largest-area donor of every node: assign in ascending-area order so the
    # biggest donor is written last.
    donors = nodes[open_ & (rec != nodes)]
    donors = donors[np.argsort(area[donors], kind="stable")]
    best = np.full(n, -1, dtype=int)
    best[rec[donors]] = donors

    path, seen, cur = [outlet], {outlet}, outlet
    while best[cur] != -1 and best[cur] not in seen and len(path) < n:
        cur = int(best[cur])
        seen.add(cur)
        path.append(cur)
    return np.array(path[::-1], dtype=int)


def _cross_section(change2d, valid2d, rec, dx, dy, candidates=None):
    """Straight line through the cell with the largest |change|, running across
    the local flow direction. `candidates` (bool 2D) limits which cells may be
    picked as that centre -- used to skip the ring next to the domain edge,
    where the outlet can carry a boundary artefact.
    Returns (rows, cols) of sampled cells, or None."""
    nrows, ncols = change2d.shape
    pickable = valid2d & np.isfinite(change2d)
    if candidates is not None:
        pickable &= candidates
    score = np.where(pickable, np.abs(change2d), -1.0)
    # keep away from the outer two rows/cols (boundary effects)
    if nrows > 6 and ncols > 6:
        score[:2, :] = -1.0
        score[-2:, :] = -1.0
        score[:, :2] = -1.0
        score[:, -2:] = -1.0
    if score.max() <= 0:
        return None
    r0, c0 = np.unravel_index(int(np.argmax(score)), score.shape)

    node = r0 * ncols + c0
    rr, rc = divmod(int(rec[node]), ncols)
    fx, fy = (rc - c0) * dx, (rr - r0) * dy
    if fx == 0 and fy == 0:
        fx, fy = dx, 0.0
    norm = float(np.hypot(fx, fy))
    px, py = -fy / norm, fx / norm  # perpendicular to flow

    step = min(dx, dy)
    half = 0.2 * max(ncols * dx, nrows * dy)
    pts = {}
    for sign in (-1, 1):
        k = 0
        while k * step <= half:
            s = sign * k * step
            c = int(round(c0 + s * px / dx))
            r = int(round(r0 + s * py / dy))
            if not (0 <= r < nrows and 0 <= c < ncols) or not valid2d[r, c]:
                break
            pts[s] = (r, c)
            k += 1
    if len(pts) < 5:
        return None
    ordered = [pts[s] for s in sorted(pts)]
    rows = np.array([p[0] for p in ordered])
    cols = np.array([p[1] for p in ordered])
    keep = np.ones(rows.size, dtype=bool)
    keep[1:] = (np.diff(rows) != 0) | (np.diff(cols) != 0)  # drop repeats
    return rows[keep], cols[keep]


def _distance(rows, cols, dx, dy):
    d = np.hypot(np.diff(cols) * dx, np.diff(rows) * dy)
    return np.concatenate([[0.0], np.cumsum(d)])


def _profile_panels(fig, gs_top, gs_bot, dist_m, z_series, labels, change, title, use_km):
    """Height lines (top) plus a change strip (bottom) sharing one x axis."""
    ax = fig.add_subplot(gs_top)
    axc = fig.add_subplot(gs_bot, sharex=ax)
    x = dist_m / 1000.0 if use_km else dist_m
    # Start / halfway / end are layered wide-to-thin (pale grey under
    # orange under purple). Over a whole basin the change is only metres
    # against hundreds of metres of relief, so the lines mostly coincide;
    # stacked like this all three stay visible there, and they separate
    # where the ground really changed. Colour-blind safe and clear of the
    # red/blue erosion and deposition fills; drawn above the fills.
    styles = [dict(color="#bdbdbd", lw=5.0, solid_capstyle="round", zorder=3),
              dict(color="#E69F00", lw=2.6, zorder=4),
              dict(color="#5E2A84", lw=1.1, zorder=5)]
    for z, lab, st in zip(z_series, labels, styles):
        ax.plot(x, z, label=lab, **st)
    z0, z1 = z_series[0], z_series[-1]
    ax.fill_between(x, z0, z1, where=z1 < z0, color="#b2182b", alpha=0.35, lw=0, interpolate=True)
    ax.fill_between(x, z0, z1, where=z1 > z0, color="#2166ac", alpha=0.35, lw=0, interpolate=True)
    ax.set_ylabel("Ground height (m)")
    ax.set_title(title, fontsize=11.5, fontweight="bold", loc="left")
    ax.legend(fontsize=8.5, loc="best", framealpha=0.9)
    ax.grid(alpha=0.3)
    plt.setp(ax.get_xticklabels(), visible=False)

    axc.fill_between(x, 0, change, where=change < 0, color="#b2182b", alpha=0.8, lw=0, interpolate=True)
    axc.fill_between(x, 0, change, where=change > 0, color="#2166ac", alpha=0.8, lw=0, interpolate=True)
    axc.axhline(0, color="0.4", lw=0.8)
    axc.set_ylabel("Change (m)", fontsize=9)
    axc.set_xlabel(f"Distance along the line ({'km' if use_km else 'm'})")
    axc.grid(alpha=0.3)
    if np.isfinite(change).any():
        i = int(np.nanargmax(np.abs(change)))
        v = float(change[i])
        word = "lowered" if v < 0 else "raised"
        axc.annotate(f"most {word}: {abs(v):.1f} m", xy=(x[i], v),
                     xytext=(0.99, 0.08 if v < 0 else 0.85), textcoords="axes fraction",
                     ha="right", fontsize=9,
                     arrowprops=dict(arrowstyle="->", color="0.3", lw=0.8))


def plot_change_profiles(grid, terrain_snapshots, times, output_path,
                         change=None, uplift_removed=False):
    """Two ground-height profiles at the start, halfway point and end of the
    run, with a small change strip under each, plus a locator map:

    1. along the main flow path (see main_flow_path) -- top end to outlet;
    2. a straight cross-section through the cell that changed most, across
       the local flow direction.

    If the flow path is too short to be meaningful (very flat or tiny
    domain) only the cross-section is drawn, with a note saying why.

    terrain_snapshots: list of 1D elevation arrays (NaN outside the domain).
    change: optional 1D change array to rank "changed most" (defaults to
    final - initial; pass the uplift-removed change when tectonics ran).
    Needs a routed drainage network on the final terrain (refresh_drainage).
    """
    try:
        import matplotlib.gridspec as gridspec

        if not terrain_snapshots or "flow__receiver_node" not in grid.at_node:
            logger.info("Profile plot skipped: no snapshots or no flow routing.")
            return None

        shape = grid.shape
        nrows, ncols = shape
        dx, dy = float(grid.dx), float(grid.dy)
        z0 = np.asarray(terrain_snapshots[0], dtype=float)
        zm = np.asarray(terrain_snapshots[len(terrain_snapshots) // 2], dtype=float)
        z1 = np.asarray(terrain_snapshots[-1], dtype=float)
        t_mid, t_end = float(times[len(times) // 2]), float(times[-1])
        chg = np.asarray(change, dtype=float) if change is not None else (z1 - z0)

        valid = np.isfinite(z0) & np.isfinite(z1) & (
            np.asarray(grid.status_at_node) != grid.BC_NODE_IS_CLOSED)
        path = main_flow_path(grid, valid=valid)
        path_ok = path.size >= _MIN_PATH_CELLS

        edge = np.array(grid.status_at_node != grid.BC_NODE_IS_CORE).reshape(shape)
        edge_ring = _dilate_mask(_dilate_mask(edge))
        cross = _cross_section(chg.reshape(shape), valid.reshape(shape),
                               _single_receivers(grid), dx, dy, candidates=~edge_ring)
        if not path_ok and cross is None:
            logger.info("Profile plot skipped: no usable flow path or cross-section.")
            return None

        use_km = max(ncols * dx, nrows * dy) >= 2000.0
        labels = ["Start (year 0)", f"Halfway (year {t_mid:.0f})", f"End (year {t_end:.0f})"]

        fig = plt.figure(figsize=(15, 9))
        outer = gridspec.GridSpec(1, 2, width_ratios=[1.0, 1.35], wspace=0.22, figure=fig)
        # rows: profile 1, its change strip, spacer, profile 2, its change strip
        right = gridspec.GridSpecFromSubplotSpec(5, 1, subplot_spec=outer[1],
                                                 height_ratios=[3, 1.1, 0.75, 3, 1.1], hspace=0.12)

        # Locator map
        ax_map = fig.add_subplot(outer[0])
        draw_hillshade(ax_map, z1, shape)
        if path_ok:
            pr, pc = np.divmod(path, ncols)
            ax_map.plot(pc, pr, color="#1f77b4", lw=2.6, label="Main flow path")
            ax_map.annotate("Start", (pc[0], pr[0]), color="#1f77b4", fontsize=10, fontweight="bold",
                            xytext=(4, 4), textcoords="offset points")
            ax_map.annotate("Outlet", (pc[-1], pr[-1]), color="#1f77b4", fontsize=10, fontweight="bold",
                            xytext=(4, -12), textcoords="offset points")
        if cross is not None:
            cr, cc = cross
            ax_map.plot(cc, cr, color="#ff7f0e", lw=2.6, label="Cross-section")
            ax_map.annotate("C", (cc[0], cr[0]), color="#ff7f0e", fontsize=11, fontweight="bold",
                            xytext=(4, 4), textcoords="offset points")
            ax_map.annotate("D", (cc[-1], cr[-1]), color="#ff7f0e", fontsize=11, fontweight="bold",
                            xytext=(4, 4), textcoords="offset points")
        ax_map.legend(loc="upper right", fontsize=9, framealpha=0.9)
        ax_map.set_title("Where the profiles are", fontsize=11.5, fontweight="bold", loc="left")
        apply_map_axes(ax_map, shape, (dx, dy))

        # Profile 1: main flow path
        if path_ok:
            _profile_panels(fig, right[0], right[1], _distance(pr, pc, dx, dy),
                            [z0[path], zm[path], z1[path]], labels, chg[path],
                            "Along the main flow path (Start → Outlet)", use_km)
        else:
            ax_note = fig.add_subplot(right[0:2])
            ax_note.axis("off")
            ax_note.text(0.5, 0.5, "No clear main flow path here (the land is too flat or the\n"
                         "area too small) — see the cross-section below.",
                         ha="center", va="center", fontsize=11, color="0.35")

        # Profile 2: cross-section through the biggest change
        if cross is not None:
            node_ids = cr * ncols + cc
            _profile_panels(fig, right[3], right[4], _distance(cr, cc, dx, dy),
                            [z0[node_ids], zm[node_ids], z1[node_ids]], labels, chg[node_ids],
                            "Across the spot that changed most (C → D)", use_km)
        else:
            ax_note = fig.add_subplot(right[3:5])
            ax_note.axis("off")
            ax_note.text(0.5, 0.5, "No cross-section available.", ha="center", va="center",
                         fontsize=11, color="0.35")

        fig.suptitle("Profiles: How Much the Ground Changed", fontsize=14, fontweight="bold", y=0.985)
        fig.text(0.5, 0.945,
                 "Ground height along two lines at the start, halfway and end of the run. "
                 "Red = ground lowered (eroded), blue = ground raised (deposited)"
                 + (" — tectonic uplift removed from the change" if uplift_removed else ""),
                 ha="center", fontsize=9.5, color="0.40", style="italic")
        fig.subplots_adjust(left=0.05, right=0.98, top=0.9, bottom=0.07)
        plt.savefig(output_path)
        plt.close()
        return output_path
    except Exception as e:
        logger.error(f"Profile plot failed: {e}", exc_info=True)
        return None
