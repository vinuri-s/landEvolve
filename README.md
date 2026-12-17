# LandEvolve

LandEvolve is a desktop application for simulating and visualizing landscape evolution. It's powered by the **Landlab Landscape Evolution Model**, combining a scientific engine with a PyQt6 desktop interface.

## 🚀 Getting Started

### Prerequisites
*   Python 3.10 or higher

### Installation & Running

#### macOS / Linux
```bash
python -m venv qt_env
source qt_env/bin/activate
pip install -r requirements.txt
python main.py
```

#### Windows
```powershell
python -m venv qt_env
qt_env\Scripts\activate
pip install -r requirements.txt
python main.py
```

> On first launch the app creates and seeds its SQLite database automatically (`app/data/db/app_data.db`, git-ignored). Input DEMs aren't seeded — you browse for them at run time. Seeding is idempotent, so re-running never overwrites your data.

## ▶️ Usage

Every field in *Input Setup*, the process picker, and each process's own parameters has a small **ⓘ** info icon — hover it for a plain-language explanation.

1. **Browse for an input DEM** in *Input Setup*. The *Location Preview* map centres on it and shows its size, resolution (in the CRS's own unit: m, ft or degrees), CRS, and elevation range. If the DEM has no usable coordinate system, the map isn't moved and a short note says its location is unknown; it can still be simulated.
2. **Set the run length**: *Total Duration* and *Time Step* (`dt`). If the duration isn't a whole number of steps, the last step is shortened so the run covers exactly the duration you entered.
3. **Where water leaves the map** (*Water Leaves Through*) is set automatically when the DEM loads: *One outlet* when most of the area (75% or more) drains to one exit, as in a catchment clipped along its ridges, otherwise *Every edge* (a square cut out of a larger landscape, a hillside, a terrace or a whole mountain). A line under the setting says what was chosen and why, and the map marks where the water leaves (the outlet, or the biggest exits with their shares); the **Show Outlet (Blue)** tick under the map, on by default, hides these marks. If a river or stream flows into the area from outside, the line warns about it and the map marks where it enters (▲): its upstream water isn't in the model, so include more of the area upstream for accurate results. You can still change the setting; choosing *One outlet* for an area that doesn't drain to one outlet asks before running.
4. *(Optional)* In **Sites to Assess**, choose a file of places to report on (shapefile, GeoPackage, KML/KMZ, GeoJSON or a CSV of points) — see below.
5. **Select earth surface processes**: click **+ Add Process** and pick from the 8 available — e.g. *Water Flow Routing*, *Erosion & Sediment Transport*, *Hillslope Soil Creep*, *Rainfall & Runoff*, *Vegetation Cover*, *Rock Layers*, *Tectonic Uplift*. *Water Flow Routing* is flagged **Required**, since the Erosion processes need it to run.
6. **Choose an output folder** — its own step at the end of setup. Each run writes to a numbered `simulation_<N>/` subfolder there.
7. **Run Simulation** — runs on a background thread, so the UI stays responsive.
8. **Explore results**: 2D Visualization, 3D Visualization, Terrain Evolution, Erosion Timeline, Site Impact (if used), and Analysis Plots. A one-line summary of how much changed sits in the bottom bar, and **ⓘ Run Details** (top right) shows the settings used (including where water leaves the map and the feature-tracking settings, with when the feature was first affected), run time and memory.

### Assessing Impact on Sites

Get a report for particular places — heritage sites, roads and other long-lived infrastructure, a stretch of river or a terrace: whether they erode or get buried, by how much, and when change first reaches them.

1. In **Sites to Assess (optional)**, choose a file with your sites; that is all it takes to turn the assessment on, and the ✕ beside it removes the file again. One row per site, in any of: shapefile, GeoPackage, KML/KMZ (e.g. from Google Earth), GeoJSON, or a CSV with `lon`/`lat` (or `x`/`y`, `easting`/`northing`) columns. Any coordinate system works. Points become a 20 m circle and lines a 10 m wide strip; names come from a `name` (or `site`, `title`, `id`) column. The sites are drawn on the preview map as the run will see them, with their names; the **Show Sites (White)** tick under the map hides them again (they are still assessed).
2. *(Optional)* **Change That Counts (m)** — how much the ground must change for a site to count as affected. Leave it blank for the automatic `0.1 m`, about the smallest change a repeat LiDAR survey can reliably detect.
3. Run as usual, then open the **Site Impact** tab: a table with one row per site (status, when first affected, deepest lowering, highest raising, soil lost, sediment laid down, share of the site that changed), the sites outlined on the whole change map with a numbered badge each (numbers match the table, so no names cover the change), and a chart of each site's change over time. The map is live: click a site in the table and the map zooms to it and flashes its outline; click one of its numbers and it marks where that happened (the first change, the deepest lowering or highest raising) or lights up the cells it counts (soil lost, sediment laid down, area changed). Scroll to zoom, drag to move, **Whole map** to go back.
4. The same black outlines and numbers are drawn on the 2D Difference Map, the Erosion / Deposition maps, the Erosion Timeline and the 3D view, in a neutral black so they don't look like erosion or deposition. Each has a way to hide them: a **Show Sites** tick (2D tab, Analysis Plots, Site Impact map), a **Hide sites / Show sites** button (timeline) or the **Sites** legend entry (3D, where they are drawn on the Difference Map only).

Status: **Stable** — nowhere on the site changed by the change that counts; **Changing** — some of it did; **Major change** — a quarter or more of it did, or some part changed by five times as much. Tectonic uplift is left out throughout; first affected is interpolated between time steps. Sites outside the DEM's data are listed as not tracked.

The same results are saved for GIS: `sites.gpkg` (your sites with every number as attributes — open it in QGIS or ArcGIS and colour by status), `sites_summary.csv` and `sites_over_time.csv`.

### Outputs
Each run writes to `simulation_<N>/` inside the chosen output folder (`resources/outputs/` by default):
*   `init.png` / `final.png` / `diff.png` and matching `.tif` GeoTIFFs — elevation and change maps
*   `mask.tif`, `drainage_network.tif`, `soil_thickness.tif` — for use in GIS software
*   `view_3d_comparison.html`, `terrain_timeline.html`, `sediment_timeline.html` — interactive views
*   `dem_snapshots/`, `difference_snapshots/` — a GeoTIFF for year 0 and **every** time step, for GIS: the elevation, and the change since the start (m; tectonic uplift removed when it ran). File names give the step and year, e.g. `dem_003_t30.tif`. Unlike the interactive timelines, these are never thinned out, so a long run with a small time step makes many files (about 1.4 MB per step for a 240,000-cell DEM)
*   Analysis plots (`mask.png`, `erosion_deposition_separate.png`, `flux.png`, `profiles.png`, `drainage_network.png`, `soil_thickness.png`)
*   `input_reprojected.tif` — only if the input DEM was in degrees: the UTM grid the run actually used
*   `sites.gpkg`, `sites_summary.csv`, `sites_over_time.csv`, `sites_map.png`, `sites_change.png` — only if sites were tracked
*   `simulation_details.txt` — the run (ID, results folder, software versions), the input DEM (full path, grid, cell size, coordinate system, area), the settings and processes with their exact parameters, a plain results summary (volumes removed, laid down and washed out, extremes, area split), run time and peak memory, and the progress log

## 📦 Packaging

Build a standalone executable (bundles Landlab, Rasterio, PyQt6, etc.) with PyInstaller:
```bash
python build_executable.py
```
The database and input DEMs are never bundled — the packaged app creates/seeds its DB on first launch just like a dev checkout, and DEMs are always browsed from the user's filesystem. Run the result from `dist/LandEvolve/` (`.app` on macOS, `.exe` on Windows).

## 🏗️ Project Structure

A layered architecture: `app/ui` (PyQt6 views) → `app/controllers` (thin UI-to-service handlers) → `app/services` (business logic bridging UI, data, and engine) → `app/engine` (pure simulation logic, isolated from UI/DB) and `app/data` (SQLAlchemy models/repositories) in parallel, with `app/core` (config, constants, shared utilities) underneath everything.

## 🛠️ Technologies & Stack

*   **Core**: Python 3.10+, PyQt6, PyQt6-WebEngine
*   **Simulation**: Landlab, NumPy, Rasterio, GeoPandas, Fiona; Numba optionally accelerates a corrected SPACE inner loop (falls back safely if absent)
*   **Visualization**: Matplotlib (2D), Plotly (interactive 3D)
*   **Data**: SQLAlchemy (SQLite)

## 🧩 Key Modules

*   **UI** (`app/ui`) — `HomeWindow` (landing screen), `SimulationWindow` (the main window: a Setup tab plus one closable tab per run), `SimulationRunView` (one run's tab: progress, then tabbed results — 2D, 3D, Terrain Evolution, Erosion Timeline, Site Impact, Analysis Plots; see [Visualizations & Plots](#-visualizations--plots)), `SimulationWorker` (background simulation thread) and `TaskWorker` (background thread for building the 3D view).
*   **Controllers** (`app/controllers`) — thin handlers between views and services. `ComponentController` resolves each process's plain-language display name and "Required" badge from the database (see Data Layer).
*   **Services** (`app/services`) — `SimulationService`, `ComponentService`, `ShapefileService`, `LithologyService`, `VegetationService`: business logic bridging the UI to data and the engine.
*   **Engine** (`app/engine`) — the scientific core. `SimulationRunner` drives the timestep loop; `RasterModel` loads a DEM into a Landlab grid. Each process in `components.py` wraps a Landlab class or (for precipitation, vegetation, and tectonic uplift, which Landlab has no equivalent for) custom logic. They communicate only through shared grid fields, in a fixed order each step:

    ```
    Precipitation → Vegetation → FlowAccumulator → DepthDependentDiffuser → SPACE → LithoLayers → Tectonics
    ```

    Water Flow Routing (`FlowAccumulator`) is required by both Erosion processes to receive discharge, but *not* by Hillslope Soil Creep, which computes its own slope independently.
*   **Data** (`app/data`) — `Database.create_tables()` creates the schema and additively migrates existing databases forward (adds any column a model has that an existing table doesn't — safe for a packaged build's DB surviving an app upgrade). `Component`/`ComponentParam` carry presentation metadata (`display_name`, units, descriptions, prerequisite badges) so technical Landlab names never reach the UI; `seed.py` backfills it for databases from an older version.

## 📊 Visualizations & Plots

Spatial plots share a common treatment: drawn over a shaded-relief hillshade for topographic context, with change maps on a symmetric red/blue scale (0 = white) so unchanged ground is never miscoloured. On **Tectonics** runs, a "Remove tectonic uplift" toggle (on by default) switches change maps and the Erosion/Deposition mask to the geomorphic signal instead of the uplift-swamped total.

*   **2D Visualization** — Initial/Final elevation and the Difference map. Zoom with the + / − / fit icons or Ctrl + scroll; drag to pan.
*   **3D Visualization** — interactive Plotly surface, Input/Output/Difference modes, drawn in the area's real proportions. Heights are at true scale unless the area is flat for its size (relief under a tenth of its longest side, as in a large basin or low terraces); then they are stretched just enough to read the shape, at most 3× (the Castle Hill basin shows at 1.5×). This is set automatically (no control to choose), and the caption always says which; with the run's sites (if any) lying on the terrain in Difference Map mode. Built in the background after the run, so the window stays responsive.
*   **Terrain Evolution** / **Erosion Timeline** — scrubbable animations of the surface, or cumulative change, over time (one frame per timestep, capped at 300 for long runs).
*   **Site Impact** — one row of numbers per tracked site with its status, the sites on the whole change map, and their change over time.
*   **Analysis Plots** — a list of plots with a viewer (**◀ Hide list** gives the plot the whole width), most important first: the erosion/deposition map, which also marks where change first started (circle) and where it was biggest (star); separate erosion and deposition maps, each on its own scale (so small deposits such as a lake filling in aren't hidden by larger erosion); the sediment budget over time, including how much was washed out of the area; profiles along the main flow path and across the biggest change; the drainage network (channel cells only, darker and thicker for bigger streams); and soil thickness.

## ⚠️ Input DEM Requirements

Violating these produces physically meaningless output (typically a runaway "deposition" spike):

*   **Match the DEM to the *Water Leaves Through* setting.**
    *   *One outlet*: every edge is closed except the **pour point**, the edge cell that the largest drainage area flows to (where the main river leaves), found by routing flow with depressions filled. This is more reliable than the lowest edge cell, which can land off the river on a noisy edge, a flat valley floor or a lake shore. Data cells cut off from the catchment by the clipping are closed.
    *   *Every edge*: water and sediment leave through every edge of the map and every cell next to NoData. Use it for any area that is not one clipped catchment, such as a square cut-out, a hillside or a whole mountain.
    *   The setup screen checks this for you: it routes flow on a coarsened copy of the DEM with every edge open and measures the share of the area that reaches the busiest outlet (`app/engine/drainage_check.py`). Clipped catchments score 80–98%; volcano cones and rectangular tiles cut across valleys score far less. At 75% or more *One outlet* is chosen, otherwise *Every edge*; overriding to *One outlet* below 75% is flagged, since it would force the rest of the water over ridges and pile sediment against the closed map edges. The same routing gives the exits shown on the map. Rivers flowing in are found by walking round the map frame: a valley crossing it (a low point at least 10 m, and 3% of the area's relief, below the higher ground within 1.5 km either side) whose floor drops going into the area. Only the straight map frame is checked; the NoData edge of a clipped catchment is its divide, where nothing flows in. The user's area is never changed.
*   **You don't need to pre-fill pits.** Internal depressions are rerouted automatically each step (adds real per-step cost on large grids).
*   **Runs at full native resolution** — only the 3D viewer downsamples, for rendering only. Clip/coarsen a very large tile if a run is too heavy.
*   **Works in metres, at the origin.** A geographic (degrees) DEM is auto-reprojected to UTM; the compute grid sits at `(0, 0)` regardless of the DEM's real-world location (avoids floating-point precision loss in flow routing), but output GeoTIFFs keep correct real-world georeferencing. Non-square pixels are handled correctly.
*   **Long-term time scale.** Time steps represent effective, long-term forcing, not individual storms.

## 🛡️ Reliability

*   Crashes and hangs are dumped to `logs/crash.log` (via `faulthandler`), since a native crash otherwise leaves no traceback. The previous session's log is kept as `logs/crash.previous.log`, so the evidence survives reopening the app.
*   The simulation thread is given a larger stack size to safely absorb deep recursion in Landlab's depression-filling on large grids.

## 📄 License

Released under the **MIT License** — see [LICENSE](LICENSE). © 2025 Vinuri Piyathilake.
