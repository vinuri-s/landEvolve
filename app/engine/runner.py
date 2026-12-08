from pathlib import Path

import numpy as np

from app.engine.raster_model import RasterModel
from app.engine.components import (
    FlowAccumulatorComponent,
    SpaceComponent,
    SpaceLargeScaleEroderComponent,
    DepthDependentDiffuserComponent,
    VegetationComponent,
    LithoLayersComponent,
    PrecipitationComponent,
    TectonicsComponent,
)
from app.engine.io import (
    save_geotiff,
    plot_topography,
    plot_difference,
    plot_erosion_deposition_mask,
    plot_erosion_and_deposition_separately,
    symmetric_limit,
    DIFF_SUBTITLE,
    DIFF_SUBTITLE_WITH_UPLIFT,
    GEOMORPHIC_SUBTITLE,
)
from app.engine.visualization import (
    diagnose_space_regime,
    generate_sediment_timeline_html,
    generate_terrain_timeline_html,
    generate_feature_tracking_timeline_html,
)
from app.engine.science_plots import (
    refresh_drainage,
    plot_sediment_flux,
    plot_drainage_network,
    plot_soil_thickness,
    plot_change_events_map,
    plot_change_profiles,
)
from app.core.config import Config
from app.core.constants import BoundaryModes, SimulationDefaults, SimulationParamKeys
from app.core.logging.manager import LogManager


def set_open_boundaries(grid, nodata_mask):
    """Open-edges mode: every cell on the outer edge of the area -- the grid
    perimeter and any valid cell bordering NoData -- is a fixed-height drain
    that water and sediment can leave through; NoData cells are closed.

    Use for areas that drain in several directions (a whole volcano or
    mountain, a coastal strip). Edge cells keep their starting height, so
    change right at the border is artificial; include a margin of lower
    ground around the feature of interest."""
    shape = grid.shape
    nd = np.asarray(nodata_mask, dtype=bool).reshape(shape)
    edge = np.zeros(shape, dtype=bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    # Valid cells with a NoData neighbour (8-connected) form the edge of an
    # irregular (clipped) area.
    pad = np.pad(nd, 1, constant_values=False)
    touches = np.zeros(shape, dtype=bool)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr or dc:
                touches |= pad[1 + dr:1 + dr + shape[0], 1 + dc:1 + dc + shape[1]]
    edge |= touches
    status = np.full(shape, grid.BC_NODE_IS_CORE, dtype=np.uint8)
    status[edge] = grid.BC_NODE_IS_FIXED_VALUE
    status[nd] = grid.BC_NODE_IS_CLOSED
    grid.status_at_node[:] = status.ravel()


def _select_pour_point(grid, z, nodata_value=-9999.0):
    """Pick the catchment outlet when several edge cells tie for the lowest
    elevation, so ``set_watershed_boundary_condition`` can't choose one.

    Rather than guess (which can place the outlet on a hydrologically wrong
    cell and distort the whole drainage network), this finds the physically
    correct outlet — the **pour point**, i.e. the edge cell the largest
    drainage area flows to. It opens the whole perimeter, routes flow with
    depression rerouting (so pits don't truncate the network on unfilled DEMs),
    and returns the open edge node with the maximum drainage area.

    Returns the chosen node id (int). The grid's boundary status is left in the
    temporary all-perimeter-open state; the caller is expected to immediately
    set the real watershed boundary via ``set_watershed_boundary_condition_outlet_id``.

    Depression rerouting (`reaccumulate_flow=True`) recurses through
    Landlab's Braun & Willett stack-building algorithm with no depth guard,
    and can crash the whole process (native stack overflow) on a
    large/complex drainage network -- see FlowAccumulatorComponent in
    components.py for the full explanation and how it's mitigated (a larger
    native stack on the simulation's background thread, see
    ``app/ui/workers.py``).
    """
    from landlab.components import FlowAccumulator, LakeMapperBarnes

    nodata = (z == nodata_value)

    # Temporary boundary conditions: every edge cell open, NoData closed,
    # everything else interior — so flow can reach and exit at any edge.
    grid.status_at_node[:] = grid.BC_NODE_IS_CORE
    grid.status_at_node[grid.perimeter_nodes] = grid.BC_NODE_IS_FIXED_VALUE
    grid.status_at_node[nodata] = grid.BC_NODE_IS_CLOSED

    if "_pourpoint_fill__surface" not in grid.at_node:
        grid.add_zeros("_pourpoint_fill__surface", at="node")

    FlowAccumulator(grid, flow_director="FlowDirectorD8").run_one_step()
    LakeMapperBarnes(
        grid,
        method="D8",
        surface="topographic__elevation",
        fill_surface="_pourpoint_fill__surface",
        fill_flat=False,
        redirect_flow_steepest_descent=True,
        reaccumulate_flow=True,
        ignore_overfill=True,
    ).run_one_step()

    da = grid.at_node["drainage_area"]
    edge = grid.perimeter_nodes
    valid = edge[z[edge] != nodata_value]
    if valid.size == 0:
        # No valid edge cell (degenerate): fall back to the lowest real node.
        allnodes = np.where(~nodata)[0]
        return int(allnodes[np.argmin(z[allnodes])])
    # Pour point: the open edge cell the most upstream area drains to.
    return int(valid[np.argmax(da[valid])])


class SimulationRunner:

    def __init__(self, sim_params, progress_callback=None):
        self.params = sim_params
        self.progress_callback = progress_callback

        self.sim_id = sim_params.get('simulation_number', 0)
        # User-selectable per run (Simulation Setup's Output Folder field);
        # falls back to the app's own default outputs location if the caller
        # didn't set one (e.g. an older/partial sim_params payload).
        output_base_dir = sim_params.get('output_base_dir') or Config.OUTPUTS_DIR
        self.output_dir = Path(output_base_dir) / f"simulation_{self.sim_id}"
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Persist the run narrative to engine.log, tagged with the simulation id
        # so a single run's lines are greppable even across concurrent runs.
        self._logger = LogManager.get_logger("engine")

    def log(self, p, msg):
        # The engine logger writes to the console as well as engine.log.
        line = f"[sim {self.sim_id}] [{p}%] {msg}"
        self._logger.info(line)
        if self.progress_callback:
            self.progress_callback(p, msg)

    @staticmethod
    def _headline_summary(change, class_info, grid, total_time, uplift_removed=False):
        """Plain headline numbers for the results banner: volumes moved, the
        deepest lowering / highest raising, and how much of the area eroded,
        stayed stable or received sediment (same classes as the
        erosion/deposition map)."""
        v = np.asarray(change, dtype=float)
        v = v[np.isfinite(v)]
        cell_area = float(grid.dx) * float(grid.dy)
        fr = class_info.get("fractions", {}) if class_info else {}
        eroded = float(-v[v < 0].sum() * cell_area) if v.size else 0.0
        deposited = float(v[v > 0].sum() * cell_area) if v.size else 0.0
        return {
            "period_years": float(total_time),
            "area_km2": float(v.size * cell_area / 1e6),
            "eroded_volume_m3": eroded,
            "deposited_volume_m3": deposited,
            "net_loss_m3": eroded - deposited,
            "max_lowering_m": float(max(-v.min(), 0.0)) if v.size else 0.0,
            "max_raising_m": float(max(v.max(), 0.0)) if v.size else 0.0,
            "pct_eroding": 100.0 * (fr.get(-2, 0.0) + fr.get(-1, 0.0)),
            "pct_stable": 100.0 * fr.get(0, 0.0),
            "pct_depositing": 100.0 * (fr.get(1, 0.0) + fr.get(2, 0.0)),
            "stable_threshold_m": float(class_info.get("stable", 0.0)) if class_info else 0.0,
            "uplift_removed": bool(uplift_removed),
        }

    def _set_catchment_boundary(self, grid, z):
        """Catchment mode: close every edge except the single outlet (the
        lowest edge cell, or the pour point when several tie)."""
        try:
            grid.set_watershed_boundary_condition(
                z,
                nodata_value=-9999.0,
                return_outlet_id=True,
                remove_disconnected=True,  # drop catchment cells isolated by clipping
            )
        except ValueError as exc:
            # Landlab refuses to choose when several edge cells tie for the lowest
            # elevation (a wide/flat outlet, or a tile that isn't cleanly one
            # single-outlet catchment). Best practice is to fix the input DEM, but
            # so a run never just crashes we fall back to the physically correct
            # outlet — the pour point (edge cell with the largest drainage area).
            if "outlet" not in str(exc).lower():
                raise
            self.log(8, "Multiple edge cells tie for the lowest elevation; "
                        "selecting the pour point (largest drainage area) as the outlet.")
            outlet_id = _select_pour_point(grid, z, nodata_value=-9999.0)
            grid.set_watershed_boundary_condition_outlet_id(
                outlet_id, z, nodata_value=-9999.0,
            )
            self.log(10, f"Outlet set to node {outlet_id} (pour point). "
                        "For best accuracy, clip the DEM to a single-outlet catchment.")

    def _name(self, comp):
        return getattr(comp, "name", None) or getattr(comp, "__name__", None)

    def _build(self, name, grid, params):

        if name == "VegetationComponent":
            # Vegetation class definitions are injected into sim_params by the
            # service layer; the engine stays database-isolated.
            veg_classes = self.params.get("vegetation_classes", {})
            return VegetationComponent(grid, vegetation_classes=veg_classes, **params)
        if name == "PrecipitationComponent":
            return PrecipitationComponent(grid, **params)
        if name == "TectonicsComponent":
            return TectonicsComponent(grid, **params)
        if name == "FlowAccumulatorComponent":
            return FlowAccumulatorComponent(grid, **params)
        if name == "SpaceComponent":
            return SpaceComponent(grid, **params)
        if name == "SpaceLargeScaleEroderComponent":
            return SpaceLargeScaleEroderComponent(grid, **params)
        if name == "DepthDependentDiffuserComponent":
            return DepthDependentDiffuserComponent(grid, **params)
        if name == "LithoLayersComponent":
            return LithoLayersComponent(grid, **params)

        return None

    def run(self):

        tif = self.params["input_tiff_path"]
        total_time = self.params["simulation_period"]
        dt = self.params["time_step"]
        first_effect_threshold = float(self.params.get(
            SimulationParamKeys.FIRST_EFFECT_THRESHOLD, SimulationDefaults.FIRST_EFFECT_THRESHOLD))

        self.log(5, "Loading DEM...")
        rm = RasterModel(geo_tiff_file=tif)
        grid = rm.grid
        self.log(6, f"Grid size: {grid.shape[0]} rows x {grid.shape[1]} cols "
                    f"({grid.number_of_nodes:,} cells)")

        # A DEM in degrees is warped to UTM, so its grid no longer matches the
        # source file's shape or transform. Every output GeoTIFF and the
        # feature mask are then georeferenced from a copy of the warped grid.
        ref_tif = tif
        if rm.was_reprojected:
            ref_tif = rm.write_grid_reference(str(self.output_dir / "input_reprojected.tif"))
            self.log(6, "DEM was in degrees; reprojected to UTM metres for the run.")

        # NoData cells (loaded as NaN by RasterModel) are the void surrounding an
        # irregular catchment — often the majority of a clipped LiDAR tile. They
        # must be excluded from the domain: left in, they sit as core nodes with
        # garbage elevation and all flow/sediment routes into them, producing the
        # runaway "deposition" spike. Mark them closed and drain the catchment
        # through its single lowest edge outlet.
        z = grid.at_node["topographic__elevation"]
        self._nodata_mask = np.isnan(z)
        # Replace NaN with a finite sentinel so it never enters the solvers; the
        # mask is re-applied to NaN for plotting after the run.
        z[self._nodata_mask] = -9999.0
        if self.params.get(SimulationParamKeys.BOUNDARY_MODE) == BoundaryModes.OPEN:
            # Whole mountains, volcanoes and other areas that drain in several
            # directions have no single outlet; forcing one would pond water
            # against closed edges. Here every edge lets water and sediment out.
            set_open_boundaries(grid, self._nodata_mask)
            self.log(8, "Water and sediment can leave through every edge of the map (whole mountain mode).")
        else:
            self._set_catchment_boundary(grid, z)

        initial = grid.at_node["topographic__elevation"].copy()
        initial[self._nodata_mask] = np.nan  # keep the void masked in plots

        self.log(15, "Building components...")

        precip_conf, veg_conf, flow_conf, hill_conf, ero_conf, lith_conf, tect_conf = [], [], [], [], [], [], []

        for c in self.params["selected_components"]:
            name = self._name(c["component"])
            if name == "PrecipitationComponent":
                precip_conf.append(c)
            elif name == "TectonicsComponent":
                tect_conf.append(c)
            elif name == "VegetationComponent":
                veg_conf.append(c)
            elif name == "FlowAccumulatorComponent":
                flow_conf.append(c)
            elif name == "DepthDependentDiffuserComponent":
                hill_conf.append(c)
            elif name in ("SpaceComponent", "SpaceLargeScaleEroderComponent"):
                ero_conf.append(c)
            elif name == "LithoLayersComponent":
                lith_conf.append(c)
            else:
                self._logger.warning(f"[sim {self.sim_id}] Unknown component '{name}' ignored.")

        # When Precipitation or Vegetation drives/modulates runoff, FlowAccumulator
        # must not overwrite `water__unit_flux_in` with its own scalar runoff_rate.
        # Landlab's FlowAccumulator, given a non-None runoff_rate AND a field that
        # already exists, *replaces* the field outright with
        # np.broadcast_to(runoff_rate, n) -- a read-only view, not a copy. Any
        # later in-place write into that field (VegetationComponent re-applies its
        # runoff multiplier every step; PrecipitationComponent writes its own base
        # every step) then raises "ValueError: assignment destination is
        # read-only". Both build *before* FlowAccumulator, so by the time
        # FlowAccumulator's own constructor runs, the field already exists and
        # would trigger that replacement -- dropping runoff_rate here makes
        # FlowAccumulator just read the field Precipitation/Vegetation manage
        # instead.
        # With Vegetation but no Precipitation, nothing else sets the runoff
        # base, so seed the field with FlowAccumulator's runoff_rate first;
        # Vegetation then captures it as its base instead of a default of 1.
        if veg_conf and not precip_conf:
            runoff = next((c.get("params", {}).get("runoff_rate") for c in flow_conf
                           if c.get("params", {}).get("runoff_rate") is not None), None)
            if runoff is not None and "water__unit_flux_in" not in grid.at_node:
                grid.add_field("water__unit_flux_in",
                               np.full(grid.number_of_nodes, float(runoff)), at="node")
        if precip_conf or veg_conf:
            for c in flow_conf:
                c.get("params", {}).pop("runoff_rate", None)

        # Build order: Precipitation before Vegetation so the runoff base exists
        # when Vegetation captures it; Litho before Space so K_sp exists at init.
        build_confs = precip_conf + veg_conf + flow_conf + lith_conf + hill_conf + ero_conf + tect_conf

        built = {}
        for c in build_confs:
            name = self._name(c["component"])
            p = c.get("params", {}).copy()

            if name == "PrecipitationComponent":
                p["total_time"] = total_time  # needed for the Trend mode ramp
            if name in ("PrecipitationComponent", "TectonicsComponent"):
                # The grid's georeference, so Spatial-mode rasters are warped
                # into place instead of stretched to the grid's shape.
                p["grid_transform"] = rm.transform
                p["grid_crs"] = rm.crs

            inst = self._build(name, grid, p)
            if inst is not None:
                built.setdefault(name, []).append(inst)

        # Run order: Precipitation first (sets runoff) → Vegetation (modulates it)
        # → FlowAccumulator (routes it). LithoLayers AFTER Space so K_sp is
        # updated immediately after each erosion event, not one step before it.
        run_order = ["PrecipitationComponent", "VegetationComponent", "FlowAccumulatorComponent",
                     "DepthDependentDiffuserComponent",
                     "SpaceComponent", "SpaceLargeScaleEroderComponent",
                     "LithoLayersComponent",
                     "TectonicsComponent"]
        components = []
        for name in run_order:
            components.extend(built.get(name, []))

        # Whole time steps, plus one shorter final step for any remainder, so
        # the run covers exactly the period the user entered (100 yr with a
        # 30 yr step runs 30+30+30+10, not 90 yr labelled as 100).
        n_full = int(total_time // dt)
        step_dts = [dt] * n_full
        remainder = total_time - n_full * dt
        if remainder > 1e-9 * total_time:
            step_dts.append(remainder)
        steps = len(step_dts)
        t = 0.0
        
        # Setup Feature Tracker
        from app.engine.feature_tracker import FeatureTracker
        import os
        
        track_feature = self.params.get("track_feature", False)
        feature_shp = self.params.get("feature_shapefile")
        
        tracker = None
        if track_feature and feature_shp and os.path.exists(feature_shp):
            self.log(18, "Initializing Feature Tracker...")
            tracker = FeatureTracker(feature_shp, ref_tif)
            tracker.exclude_cells(self._nodata_mask)
            if tracker.mask is not None:
                tracker.record_step(0.0, grid.at_node["topographic__elevation"])
            else:
                tracker = None

        # Capture cumulative-change snapshots for the sediment-flow timeline.
        # A frame is captured every entered timestep (dt) so the timeline's
        # slider times line up exactly with the simulation's actual time_step,
        # instead of ~30 evenly-spaced samples regardless of dt -- unless that
        # would produce more than MAX_TIMELINE_FRAMES frames (nothing bounds
        # period/time_step in the UI, so a long period with a small dt could
        # otherwise mean thousands of Plotly frames and PNG snapshot pairs),
        # in which case we fall back to evenly spacing exactly that many
        # frames across the run. Also capture cumulative uplift per snapshot
        # so tectonic forcing can be removed from the sediment timeline /
        # budget (which are about erosion, not uplift).
        MAX_TIMELINE_FRAMES = 300
        timeline_snapshots = [initial - initial]  # all-zero baseline at t=0
        timeline_uplift = [initial - initial]     # uplift accumulated by t=0 (zero)
        timeline_times = [0.0]
        snapshot_every = max(1, -(-steps // MAX_TIMELINE_FRAMES))

        for i, step_dt in enumerate(step_dts):

            # Land exactly on total_time at the end (no float drift).
            t = float(total_time) if i == steps - 1 else t + step_dt

            for comp in components:
                comp.run(step_dt)

            if tracker:
                tracker.record_step(
                    t,
                    grid.at_node["topographic__elevation"],
                    getattr(grid, "_cumulative_uplift", None),
                )

            if (i + 1) % snapshot_every == 0 or i == steps - 1:
                timeline_snapshots.append(
                    grid.at_node["topographic__elevation"] - initial
                )
                upl = getattr(grid, "_cumulative_uplift", None)
                timeline_uplift.append(upl.copy() if upl is not None else (initial - initial))
                timeline_times.append(t)

            if i % max(1, steps // 20) == 0:
                self.log(int(20 + 60 * i / steps), f"Step {i}/{steps}")

        final = grid.at_node["topographic__elevation"].copy()
        final[self._nodata_mask] = np.nan  # re-mask the void for plots/rasters
        diff = final - initial

        # When tectonics ran, total change = uplift + erosion/deposition. Isolate
        # the geomorphic signal (final - initial - cumulative uplift) so the
        # erosion/deposition maps aren't swamped by uniform uplift.
        cumulative_uplift = getattr(grid, "_cumulative_uplift", None)
        geomorphic_diff = (diff - cumulative_uplift) if cumulative_uplift is not None else None
        # The mask and difference maps are about erosion/deposition, so base them
        # on the geomorphic change when tectonics is active.
        signal_diff = geomorphic_diff if geomorphic_diff is not None else diff

        self.log(85, "Saving outputs...")

        # Real cell size (metres) so every map is labelled in m/km with a
        # scale bar instead of raw grid columns/rows.
        cell_size = (float(grid.dx), float(grid.dy))

        self.log(85, "Plotting initial terrain...")
        plot_topography(initial, grid.shape, "Starting Terrain (year 0)",
                        str(self.output_dir / "init.png"), cell_size=cell_size)
        self.log(85, "Writing init.tif...")
        save_geotiff(str(self.output_dir / "init.tif"), initial, ref_tif)
        self.log(86, "Plotting final terrain...")
        plot_topography(final, grid.shape, f"Terrain After {total_time:g} Years",
                        str(self.output_dir / "final.png"), cell_size=cell_size)
        diff_sub = DIFF_SUBTITLE_WITH_UPLIFT if cumulative_uplift is not None else DIFF_SUBTITLE
        self.log(87, "Plotting difference map...")
        max_diff = plot_difference(diff, grid.shape, "Difference Map", str(self.output_dir / "diff.png"),
                                   hillshade_elev=final, subtitle=diff_sub, cell_size=cell_size)

        # Five-class erosion/deposition map (strong/moderate erosion, stable,
        # moderate/strong deposition). Its class shares also feed the
        # headline summary, so the numbers and the map always agree.
        self.log(88, "Plotting erosion/deposition map...")
        mask_png = str(self.output_dir / "mask.png")
        _, class_info = plot_erosion_deposition_mask(
            signal_diff, grid.shape, mask_png,
            uplift_removed=cumulative_uplift is not None,
            hillshade_elev=final, reference_tif=ref_tif, cell_size=cell_size)
        summary = self._headline_summary(signal_diff, class_info, grid, total_time,
                                         uplift_removed=cumulative_uplift is not None)
        self.log(88, "Plotting erosion and deposition side by side...")
        separate_change_plot = plot_erosion_and_deposition_separately(
            signal_diff, grid.shape, str(self.output_dir / "erosion_deposition_separate.png"),
            hillshade_elev=final, cell_size=cell_size,
            uplift_removed=cumulative_uplift is not None)

        self.log(89, "Writing final.tif...")
        save_geotiff(str(self.output_dir / "final.tif"), final, ref_tif)
        self.log(89, "Writing diff.tif...")
        save_geotiff(str(self.output_dir / "diff.tif"), diff, ref_tif)

        # Uplift-removed difference map + rasters (only when tectonics ran).
        geomorphic_diff_png = None
        if geomorphic_diff is not None:
            self.log(89, "Plotting geomorphic change map...")
            geomorphic_diff_png = str(self.output_dir / "diff_geomorphic.png")
            plot_difference(geomorphic_diff, grid.shape, "Geomorphic Change",
                            geomorphic_diff_png, hillshade_elev=final,
                            subtitle=GEOMORPHIC_SUBTITLE, cell_size=cell_size)
            self.log(89, "Writing diff_geomorphic.tif and uplift.tif...")
            save_geotiff(str(self.output_dir / "diff_geomorphic.tif"), geomorphic_diff, ref_tif)
            # Cumulative uplift raster, so the 3D view can subtract it on demand.
            save_geotiff(str(self.output_dir / "uplift.tif"), cumulative_uplift, ref_tif)

        # Sediment timeline and budget are about erosion/deposition, so strip the
        # tectonic uplift from each snapshot when tectonics ran.
        if cumulative_uplift is not None:
            sediment_snapshots = [s - u for s, u in zip(timeline_snapshots, timeline_uplift)]
        else:
            sediment_snapshots = timeline_snapshots

        # Actual elevation at each snapshot time, for use as the per-frame
        # hillshade backdrop in both animations below. timeline_snapshots[i]
        # is already (elevation_i - initial), so adding initial back recovers
        # the raw elevation at each snapshot without a second capture pass.
        terrain_snapshots = [initial + s for s in timeline_snapshots]

        # Interactive sediment-flow timeline (scrubbable Plotly slider). Each
        # frame is draped over the hillshade of *that same timestep's* DEM
        # (terrain_snapshots), not a single backdrop borrowed from the final
        # terrain, so early frames don't show relief that hasn't formed yet.
        self.log(90, "Building sediment timeline...")
        timeline_html = str(self.output_dir / "sediment_timeline.html")
        timeline_result = generate_sediment_timeline_html(
            sediment_snapshots, timeline_times, grid.shape, timeline_html,
            elevation=terrain_snapshots, cell_size=cell_size,
        )
        if timeline_result is False:
            timeline_html = None

        # Interactive terrain-elevation timeline (same cadence as the sediment
        # timeline above, but showing the actual elevation surface rather than
        # the erosion/deposition delta).
        self.log(90, "Building terrain evolution timeline...")
        terrain_timeline_html = str(self.output_dir / "terrain_timeline.html")
        terrain_timeline_result = generate_terrain_timeline_html(
            terrain_snapshots, timeline_times, grid.shape, terrain_timeline_html,
            cell_size=cell_size,
        )
        if terrain_timeline_result is False:
            terrain_timeline_html = None

        # Static PNG snapshot of each captured timestep, DEM and difference
        # map in their own folders (same snapshots/cadence as the two
        # interactive timelines above, just as individual images for offline
        # viewing/sharing rather than a scrubbable HTML player). A shared
        # vmin/vmax per folder (computed once, like the interactive
        # timelines) keeps colors comparable frame-to-frame.
        self.log(90, "Saving DEM and difference-map PNG snapshots...")
        dem_snapshots_dir = self.output_dir / "dem_snapshots"
        diff_snapshots_dir = self.output_dir / "difference_snapshots"
        dem_snapshots_dir.mkdir(exist_ok=True)
        diff_snapshots_dir.mkdir(exist_ok=True)

        # Min/max is associative, so it needs no concatenation. The 99th-
        # percentile scale is computed from a bounded random sample of each
        # snapshot instead of concatenating every snapshot at full
        # resolution -- on a large grid with many captured steps (e.g. a few
        # million cells x 100+ steps) that concatenation produced a
        # multi-gigabyte array and np.nanpercentile's internal sort on it
        # could run for minutes and exhaust memory, getting the whole process
        # killed by the OS. Same class of blowup the interactive timelines
        # above avoid by downsampling before computing their own scale.
        dem_vmin = min(
            (float(np.nanmin(s)) for s in terrain_snapshots if np.isfinite(s).any()),
            default=0.0,
        )
        dem_vmax = max(
            (float(np.nanmax(s)) for s in terrain_snapshots if np.isfinite(s).any()),
            default=1.0,
        )
        if dem_vmax <= dem_vmin:
            dem_vmax = dem_vmin + 1.0

        _scale_rng = np.random.default_rng(0)

        def _sample_finite(arr, n=20000):
            flat = np.asarray(arr, dtype=float).ravel()
            flat = flat[np.isfinite(flat)]
            if flat.size > n:
                flat = flat[_scale_rng.choice(flat.size, n, replace=False)]
            return flat

        diff_sample = (np.concatenate([_sample_finite(s) for s in sediment_snapshots])
                       if sediment_snapshots else np.array([]))
        diff_scale = symmetric_limit(diff_sample)

        n_pad = len(str(max(len(timeline_times) - 1, 0)))
        for i, t in enumerate(timeline_times):
            idx = str(i).zfill(n_pad)
            plot_topography(
                terrain_snapshots[i], grid.shape, f"Terrain at Year {t:.0f}",
                str(dem_snapshots_dir / f"dem_{idx}_t{t:.0f}.png"),
                vmin=dem_vmin, vmax=dem_vmax, cell_size=cell_size,
            )
            plot_difference(
                sediment_snapshots[i], grid.shape, f"Change After {t:.0f} Years",
                str(diff_snapshots_dir / f"diff_{idx}_t{t:.0f}.png"),
                vmin=-diff_scale, vmax=diff_scale,
                hillshade_elev=terrain_snapshots[i], cell_size=cell_size,
            )

        # ---- Scientific / geomorphic analysis plots ----
        self.log(92, "Generating analysis plots...")
        cell_area = float(grid.dx) * float(grid.dy)

        # Re-route flow on the final topography so drainage-based plots reflect
        # the final landscape, not the loop's transient routing state. Use the
        # SAME flow_director the run was actually configured with (falls back
        # to refresh_drainage's own Steepest/D4 default if none was set), so
        # the drainage network shown matches the algorithm that actually
        # routed flow during the simulation, not a different one.
        self.log(92, "Re-routing flow on final topography...")
        refresh_flow_director = "FlowDirectorSteepest"
        if flow_conf:
            refresh_flow_director = flow_conf[0].get("params", {}).get(
                "flow_director", refresh_flow_director)
        refresh_drainage(grid, flow_director=refresh_flow_director)

        self.log(93, "Plotting sediment flux...")
        flux_plot = plot_sediment_flux(
            sediment_snapshots, timeline_times, cell_area,
            str(self.output_dir / "flux.png"),
            uplift_removed=cumulative_uplift is not None)
        self.log(96, "Plotting drainage network...")
        drainage_network_plot = plot_drainage_network(
            grid, str(self.output_dir / "drainage_network.png"), reference_tif=ref_tif)
        self.log(97, "Plotting soil thickness...")
        soil_thickness_plot = plot_soil_thickness(
            grid, str(self.output_dir / "soil_thickness.png"), reference_tif=ref_tif)
        self.log(98, "Plotting change-events map...")
        change_events_plot = plot_change_events_map(
            sediment_snapshots, timeline_times, grid.shape,
            str(self.output_dir / "change_events.png"),
            input_tiff=ref_tif,
            change_threshold=first_effect_threshold,
            uplift_removed=cumulative_uplift is not None,
            elevation=final, cell_size=cell_size)
        self.log(98, "Plotting change profiles...")
        profile_plot = plot_change_profiles(
            grid, terrain_snapshots, timeline_times,
            str(self.output_dir / "profiles.png"),
            change=signal_diff, uplift_removed=cumulative_uplift is not None)

        science_plots = {
            "flux_plot": flux_plot,
            "drainage_network_plot": drainage_network_plot,
            "soil_thickness_plot": soil_thickness_plot,
            "change_events_plot": change_events_plot,
            "profile_plot": profile_plot,
        }

        # Use the uplift-corrected signal here too (like every other diagnostic
        # above) -- otherwise uniform tectonic uplift reads as near-universal
        # "deposition" and swamps the actual erosion/deposition regime.
        diag = diagnose_space_regime(signal_diff)

        tracker_csv = None
        tracker_plot = None
        tracker_first_effect = None
        tracker_timeline_html = None
        if tracker:
            self.log(99, "Exporting feature tracking data...")
            tracker_csv, tracker_plot, tracker_first_effect = tracker.export(
                str(self.output_dir), first_effect_threshold=first_effect_threshold,
                cell_area=float(grid.dx) * float(grid.dy),
            )
            if tracker_first_effect and tracker_first_effect.get("detected"):
                self.log(99, f"Feature first affected at ~{tracker_first_effect['time']:g} years "
                             f"(≥ {tracker_first_effect['threshold']:g} m change)")
            elif tracker_first_effect:
                self.log(99, f"Feature never changed by ≥ {tracker_first_effect['threshold']:g} m "
                             f"(max observed {tracker_first_effect['max_observed']:g} m)")

            self.log(99, "Building feature tracking timeline...")
            tracker_timeline_html = str(self.output_dir / "feature_tracking_timeline.html")
            tracker_timeline_result = generate_feature_tracking_timeline_html(
                sediment_snapshots, timeline_times, grid.shape, tracker.mask,
                tracker_timeline_html, first_effect=tracker_first_effect,
                elevation=terrain_snapshots,
            )
            if tracker_timeline_result is False:
                tracker_timeline_html = None

        self.log(100, "Done")

        return {
            "output_dir": str(self.output_dir),
            "initial_plot": str(self.output_dir / "init.png"),
            "final_plot": str(self.output_dir / "final.png"),
            "change_plot": str(self.output_dir / "diff.png"),
            "geomorphic_change_plot": geomorphic_diff_png,
            "mask_plot": mask_png,
            "separate_change_plot": separate_change_plot,
            "timeline_html": timeline_html,
            "terrain_timeline_html": terrain_timeline_html,
            "dem_snapshots_dir": str(dem_snapshots_dir),
            "diff_snapshots_dir": str(diff_snapshots_dir),
            "flux_plot": science_plots["flux_plot"],
            "drainage_network_plot": science_plots["drainage_network_plot"],
            "soil_thickness_plot": science_plots["soil_thickness_plot"],
            "change_events_plot": science_plots["change_events_plot"],
            "profile_plot": science_plots["profile_plot"],
            "summary": summary,
            "diff_max": max_diff,
            "grid_size": f"{grid.shape[0]} × {grid.shape[1]}",
            "diag_abs_max_change": diag["abs_max_change"],
            "diag_deposition_cells": diag["deposition_cells"],
            "diag_erosion_cells": diag["erosion_cells"],
            "diag_max_deposition": diag["max_deposition"],
            "diag_max_erosion": diag["max_erosion"],
            "diag_net_change": diag["net_change"],
            "diag_regime_label": diag["regime_label"],
            "tracker_csv": tracker_csv,
            "tracker_plot": tracker_plot,
            "tracker_first_effect": tracker_first_effect,
            "tracker_timeline_html": tracker_timeline_html,
        }


def run_simulation(sim_params, progress_callback=None):
    return SimulationRunner(sim_params, progress_callback).run()