"""How a DEM drains, worked out when it is loaded, so the setup screen can
choose "Water Leaves Through" by itself and show the result on the map.

* **Share to one outlet.** A clipped catchment sends almost all of its area
  to one exit point (80-98% on real catchments); a whole mountain, volcano or
  rectangular tile cut out of a larger landscape spreads its water over many
  edge cells. Forcing such an area through one outlet routes the rest across
  its divides and piles sediment against the closed map edges, so "One
  outlet" is chosen only when the share is high enough.
* **Exits.** Where the water leaves: the pour point (the edge cell most of
  the area drains to, which is where the main river leaves) and, for "Every
  edge", the next biggest exits.
* **Rivers flowing in.** A valley floor that meets the straight edge of the
  map and slopes *into* the area is a river or stream entering from outside.
  Its upstream water isn't in the model, so its erosion will be too low; the
  setup screen warns and marks where it enters.
"""
import numpy as np
import rasterio
from affine import Affine
from rasterio.enums import Resampling

# Big enough to keep the drainage pattern, small enough to answer in a few
# seconds on any DEM: the shares are whole-area figures, so a coarser copy of
# the grid gives the same answer.
MAX_CHECK_CELLS = 250_000

# "One outlet" fits when at least this share of the area drains to one exit.
# Real clipped catchments measured 80-98% (the rest is slivers along the
# clipped edge); a rectangular tile cut across valleys 65%, volcano cones ~23%.
ONE_OUTLET_MIN_SHARE = 0.75

# Exits shown for "Every edge": at most this many, each taking at least this
# share of the area, and at least EXIT_SEPARATION_M apart (one per river).
MAX_EXITS = 3
MIN_EXIT_SHARE = 0.05
EXIT_SEPARATION_M = 750.0

# Rivers flowing in: a valley at least this deep (m, and at least this share
# of the area's relief) where it crosses the map edge, whose floor drops at
# least INFLOW_MIN_DROP_M going into the area.
INFLOW_MIN_DEPTH_M = 10.0
INFLOW_MIN_DEPTH_SHARE_OF_RELIEF = 0.03
INFLOW_MIN_DROP_M = 1.0
INFLOW_VALLEY_RADIUS_M = 1500.0  # how far along the edge to look for the valley sides
INFLOW_PROBE_M = 150.0           # how far into the area the floor is checked
MAX_INFLOWS = 3


def _read_downsampled(path):
    """Elevation (NaN for NoData) on a grid of at most MAX_CHECK_CELLS cells,
    the downsampled grid's transform, the raster's CRS, and the cell size in
    the raster's own units."""
    with rasterio.open(path) as src:
        factor = max(1.0, np.sqrt(src.width * src.height / MAX_CHECK_CELLS))
        rows = max(3, int(round(src.height / factor)))
        cols = max(3, int(round(src.width / factor)))
        data = src.read(1, out_shape=(rows, cols), resampling=Resampling.average,
                        masked=True).astype("float64")
        z = data.filled(np.nan)
        transform = src.transform * Affine.scale(src.width / cols, src.height / rows)
        crs = src.crs
    z[~np.isfinite(z)] = np.nan
    return z, transform, crs, abs(transform.a), abs(transform.e)


def _cell_size_m(transform, crs, dx, shape):
    """Approximate cell width in metres (degrees converted at the area's
    latitude), for the distances used below."""
    if crs is not None and crs.is_geographic:
        lat = transform.f + transform.e * shape[0] / 2
        return dx * 111_320.0 * max(np.cos(np.radians(lat)), 0.1)
    if crs is not None:
        try:
            return dx * float(crs.linear_units_factor[1])
        except Exception:
            pass
    return dx


def _to_lonlat(rows, cols, transform, crs):
    """Map positions (lon, lat) of raster cell centres, or None without a CRS."""
    if crs is None or len(rows) == 0:
        return None if crs is None else []
    from rasterio.warp import transform as warp
    xs, ys = zip(*[transform * (c + 0.5, r + 0.5) for r, c in zip(rows, cols)])
    lons, lats = warp(crs, "EPSG:4326", list(xs), list(ys))
    return list(zip(lons, lats))


def _interior_nodata_holes(nodata2d):
    """Number of NoData patches that don't touch the map frame (lakes or
    data gaps inside the area)."""
    from scipy import ndimage
    labels, n = ndimage.label(nodata2d, structure=np.ones((3, 3)))
    frame = set(np.unique(np.r_[labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    return sum(1 for k in range(1, n + 1) if k not in frame)


def _route(z2d, dx, dy):
    """D8 routing with depressions filled and every edge of the data open.
    Returns (drainage area per raster cell, mask of the open edge cells)."""
    from landlab import RasterModelGrid
    from landlab.components import FlowAccumulator, LakeMapperBarnes
    from app.engine.runner import set_open_boundaries

    # Landlab's grid starts at the bottom row; the raster at the top.
    z = np.flipud(z2d).ravel().copy()
    nodata = np.isnan(z)
    z[nodata] = -9999.0
    grid = RasterModelGrid(z2d.shape, xy_spacing=(dx, dy))
    grid.add_field("topographic__elevation", z, at="node")
    grid.add_zeros("_check_fill", at="node")
    set_open_boundaries(grid, nodata)
    FlowAccumulator(grid, flow_director="FlowDirectorD8").run_one_step()
    LakeMapperBarnes(
        grid, method="D8", surface="topographic__elevation", fill_surface="_check_fill",
        fill_flat=False, redirect_flow_steepest_descent=True,
        reaccumulate_flow=True, ignore_overfill=True,
    ).run_one_step()
    da = np.flipud(grid.at_node["drainage_area"].reshape(z2d.shape))
    open_edge = np.flipud((grid.status_at_node == grid.BC_NODE_IS_FIXED_VALUE).reshape(z2d.shape))
    return da, open_edge


def _pick_apart(cells, scores, min_sep_cells, limit):
    """The highest-scoring cells, each at least min_sep_cells from those
    already picked (so one river gives one point)."""
    picked = []
    for i in np.argsort(scores)[::-1]:
        r, c = cells[i]
        if all(np.hypot(r - pr, c - pc) >= min_sep_cells for pr, pc, _ in picked):
            picked.append((r, c, float(scores[i])))
            if len(picked) == limit:
                break
    return picked


def _exits(da, open_edge, total_area, cell_m):
    rows, cols = np.nonzero(open_edge)
    shares = da[rows, cols] / total_area
    keep = shares >= MIN_EXIT_SHARE
    cells = list(zip(rows[keep], cols[keep]))
    if not cells:
        return []
    # One point per river: apart by EXIT_SEPARATION_M, or less on a small map.
    min_sep = min(EXIT_SEPARATION_M / cell_m, sum(open_edge.shape) / 4)
    return _pick_apart(cells, shares[keep], min_sep, MAX_EXITS)


def _frame_loop(nr, nc):
    """(row, col) of every cell on the map frame, in order round the loop:
    top left to right, right side down, bottom right to left, left side up."""
    top = [(0, c) for c in range(nc)]
    right = [(r, nc - 1) for r in range(1, nr)]
    bottom = [(nr - 1, c) for c in range(nc - 2, -1, -1)]
    left = [(r, 0) for r in range(nr - 2, 0, -1)]
    return top + right + bottom + left


def _inflows(z2d, cell_m):
    """Valley floors on the map frame that slope into the area: rivers or
    streams entering from outside.

    Walking round the frame, a valley crossing it is a low point between
    higher ground on both sides; its depth is the lower of the two shoulders
    (the highest ground within INFLOW_VALLEY_RADIUS_M either side) above the
    floor. A valley whose floor then drops going into the area is water
    coming in. Only the straight frame is checked: a NoData edge of a
    clipped catchment is its divide, where nothing flows in."""
    nr, nc = z2d.shape
    loop = _frame_loop(nr, nc)
    zl = np.array([z2d[r, c] for r, c in loop])
    n = len(loop)
    if np.isfinite(zl).sum() < 5:
        return []
    relief = float(np.nanmax(z2d) - np.nanmin(z2d))
    min_depth = max(INFLOW_MIN_DEPTH_M, INFLOW_MIN_DEPTH_SHARE_OF_RELIEF * relief)
    k = int(max(5, min(INFLOW_VALLEY_RADIUS_M / cell_m, n / 8)))
    floor_k = max(2, k // 3)

    probe_steps = max(2, int(round(INFLOW_PROBE_M / cell_m)))
    across = max(1, probe_steps // 3)

    def around(i, a, b):
        idx = [(i + d) % n for d in range(a, b + 1)]
        return zl[idx]

    cells, depths = [], []
    for i, (r, c) in enumerate(loop):
        z = zl[i]
        if not np.isfinite(z):
            continue
        near_floor = around(i, -floor_k, floor_k)
        if z > np.nanmin(near_floor):
            continue  # not the floor of the valley here
        left, right = around(i, -k, -1), around(i, 1, k)
        if not (np.isfinite(left).any() and np.isfinite(right).any()):
            continue
        depth = float(min(np.nanmax(left), np.nanmax(right)) - z)
        if depth < min_depth:
            continue
        # Straight into the area, at right angles to this side of the frame
        # (corners are skipped: "inwards" is ambiguous there).
        if r in (0, nr - 1) and c in (0, nc - 1):
            continue
        dr, dc = (1 if r == 0 else -1 if r == nr - 1 else 0,
                  1 if c == 0 else -1 if c == nc - 1 else 0)
        pr, pc = r + dr * probe_steps, c + dc * probe_steps
        if not (0 <= pr < nr and 0 <= pc < nc):
            continue
        # The lowest ground across the valley there, so a winding floor counts.
        if dr:
            win = z2d[pr, max(pc - across, 0):pc + across + 1]
        else:
            win = z2d[max(pr - across, 0):pr + across + 1, pc]
        if np.isfinite(win).any() and z - np.nanmin(win) >= INFLOW_MIN_DROP_M:
            cells.append((r, c))
            depths.append(depth)
    if not cells:
        return []
    return _pick_apart(cells, np.array(depths), k, MAX_INFLOWS)


def check_single_outlet(path):
    """Returns:
    * "share": fraction of the data area that drains to the single busiest
      outlet (0-1), and "fits_one_outlet": share >= ONE_OUTLET_MIN_SHARE;
    * "interior_holes": NoData patches inside the area;
    * "exits": up to MAX_EXITS places water leaves, biggest first, each
      {"lon", "lat", "share"} -- the first is the pour point;
    * "inflows": up to MAX_INFLOWS places a river or stream flows in from
      outside, each {"lon", "lat", "depth_m"} (the valley's depth there).
    Positions are None/empty when the DEM has no coordinate system."""
    z2d, transform, crs, dx, dy = _read_downsampled(path)
    nodata2d = np.isnan(z2d)
    if nodata2d.all():
        raise ValueError("The DEM has no elevation data.")
    cell_m = _cell_size_m(transform, crs, dx, z2d.shape)

    da, open_edge = _route(z2d, dx, dy)
    total = float((~nodata2d).sum()) * dx * dy
    exits = _exits(da, open_edge, total, cell_m)
    share = min(float(da[open_edge].max()) / total, 1.0) if open_edge.any() else 0.0
    inflows = _inflows(z2d, cell_m)

    exit_pos = _to_lonlat([e[0] for e in exits], [e[1] for e in exits], transform, crs) or []
    inflow_pos = _to_lonlat([i[0] for i in inflows], [i[1] for i in inflows], transform, crs) or []
    return {
        "share": share,
        "fits_one_outlet": share >= ONE_OUTLET_MIN_SHARE,
        "interior_holes": _interior_nodata_holes(nodata2d),
        "exits": [{"lon": lon, "lat": lat, "share": e[2]} for (lon, lat), e in zip(exit_pos, exits)],
        "inflows": [{"lon": lon, "lat": lat, "depth_m": i[2]} for (lon, lat), i in zip(inflow_pos, inflows)],
    }
