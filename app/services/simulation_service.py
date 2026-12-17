import os
from pathlib import Path
from app.core.config import Config
from app.engine.runner import run_simulation
from app.data.database import db_manager
from app.data.repositories.component_repository import ComponentRepository
from app.services.vegetation_service import VegetationService

from app.core.logging.manager import LogManager
logger = LogManager.get_logger("backend")


def _cast_default(value):
    """Turn a default stored as text into a number where it is one: "10" ->
    10, "0.5" -> 0.5, "1e-4" -> 0.0001. Anything else (names, choices, or
    values that are already numbers) is returned unchanged."""
    if not isinstance(value, str):
        return value
    for cast in (int, float):
        try:
            return cast(value)
        except ValueError:
            continue
    return value

class SimulationService:
    """
    Acts as the controller for running simulations.
    It prepares the data (fetching configuration from DB, resolving parameters)
    and then triggers the simulation engine.
    """
    def get_next_simulation_number(self, output_base_dir=None):
        """Scans `output_base_dir` (defaulting to the app's own outputs
        folder) for existing `simulation_N` subfolders and returns the next
        free N. Must be scoped to the folder the run will actually be
        written to -- users can pick a different output folder per run, and
        each folder numbers its own runs independently."""
        output_dir = Path(output_base_dir) if output_base_dir else Config.OUTPUTS_DIR
        if not output_dir.exists():
            return 1

        existing = [d for d in os.listdir(output_dir)
                   if (output_dir / d).is_dir() and d.startswith("simulation_")]
        numbers = []
        for d in existing:
            try:
                numbers.append(int(d.split("_")[1]))
            except (IndexError, ValueError):
                pass
        return max(numbers) + 1 if numbers else 1

    def run_simulation(self, sim_params, callback=None):
        """
        Prepares and runs the simulation.
        1. Fetches necessary data from Database (component defaults,
           vegetation classes).
        2. Merges user parameters with system defaults.
        3. Calls the engine runner.
        """
        # Fetch component DEFAULTS and vegetation classes from DB
        defaults_map = {}
        vegetation_classes = {}
        session = db_manager.get_session()
        try:
            comp_repo = ComponentRepository(session)
            defaults_map = comp_repo.get_all_defaults()

            # Vegetation definitions injected into params so the engine,
            # which must stay database-isolated, never touches the DB itself.
            vegetation_classes = VegetationService(session).get_classes_map()
        except Exception as e:
            # defaults_map and vegetation_classes each default to {} above
            # and are only overwritten once their own fetch succeeds, so on a
            # partial failure (e.g. vegetation_classes' fetch throws) the one
            # that already succeeded keeps its real value.
            logger.error(f"Failed to fetch data from DB: {e}")
        finally:
            session.close()

        sim_params['vegetation_classes'] = vegetation_classes
        
        # Merge defaults into selected components
        if 'selected_components' in sim_params:
            for comp_config in sim_params['selected_components']:
                # Handle both object and string name just in case
                c_name = comp_config.get('component', None)
                if hasattr(c_name, 'name'):
                    c_name = c_name.name
                
                if c_name and c_name in defaults_map:
                     user_params = comp_config.get('params', {})
                     # Start with defaults
                     merged = defaults_map[c_name].copy()
                     
                     # Cast defaults to appropriate types (guess based on string)
                     for k, v in merged.items():
                         merged[k] = _cast_default(v)
                             
                     # Override with user params (only if not empty string/None)
                     filtered_user_params = {k: v for k, v in user_params.items() if v != "" and v is not None}
                     merged.update(filtered_user_params)
                     comp_config['params'] = merged
                     
        logger.info(f"Resolved simulation parameters: {sim_params}")
        return run_simulation(sim_params, callback)

    def get_geotiff_bounds(self, tiff_path):
        """
        Extracts the bounding box (west, south, east, north) of a GeoTIFF in
        WGS84 degrees, as a dict. Returns None when the DEM can't be placed
        on a map: no CRS, a CRS that can't be converted, bounds that aren't
        valid lat/lon, or an unreadable file.
        """
        if not tiff_path or not os.path.exists(tiff_path):
            return None
        try:
            import rasterio
            from rasterio.warp import transform_bounds

            with rasterio.open(tiff_path) as src:
                if not src.crs:
                    logger.warning(f"{tiff_path} has no CRS; its location is unknown.")
                    return None
                west, south, east, north = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        except Exception as e:
            logger.error(f"Error reading bounds: {e}")
            return None

        # Validation: Lat must be -90 to 90, Lon -180 to 180
        if not (-180 <= west <= 180 and -180 <= east <= 180 and
                -90 <= south <= 90 and -90 <= north <= 90):
            logger.warning(f"Bounds {west},{south},{east},{north} are not valid WGS84 coordinates.")
            return None

        return {"west": west, "south": south, "east": east, "north": north}

    @staticmethod
    def prepare_output_folder(output_dir):
        """Creates the folder a run will write into (and any missing parents).
        Raises OSError if it can't be created or used."""
        os.makedirs(output_dir, exist_ok=True)

    @staticmethod
    def result_file_exists(path):
        """True when a result file (plot, HTML page) a run reported is on disk."""
        return bool(path) and os.path.isfile(path)

    def generate_3d_model(self, input_tiff, final_tiff_path, html_output, vmin=None, vmax=None, force_diff_mode=False, remove_uplift=False,
                          height_stretch=None):
        from app.engine.visualization import generate_3d_comparison_html
        return generate_3d_comparison_html(input_tiff, final_tiff_path, html_output, vmin=vmin, vmax=vmax, force_diff_mode=force_diff_mode, remove_uplift=remove_uplift,
                                           height_stretch=height_stretch)

    @staticmethod
    def run_has_uplift(output_dir):
        """True when a run's output folder holds a tectonic uplift raster."""
        return bool(output_dir) and os.path.exists(os.path.join(output_dir, "uplift.tif"))

    def generate_3d_for_run(self, output_dir, vmin=None, vmax=None, force_diff_mode=False, remove_uplift=False,
                            height_stretch=None):
        """Build the 3D before/after view for a finished run from the rasters
        in its output folder. Uses the run's own init.tif (not the source DEM)
        so both surfaces share one grid even if the DEM was reprojected.
        Returns (result, html_path); result is False on failure."""
        init_tif = os.path.join(output_dir, "init.tif")
        final_tif = os.path.join(output_dir, "final.tif")
        html_path = os.path.join(output_dir, "view_3d_comparison.html")
        if not (os.path.exists(init_tif) and os.path.exists(final_tif)):
            logger.error(f"3D view: init.tif/final.tif missing in {output_dir}")
            return False, html_path
        result = self.generate_3d_model(init_tif, final_tif, html_path, vmin=vmin, vmax=vmax,
                                        force_diff_mode=force_diff_mode, remove_uplift=remove_uplift,
                                        height_stretch=height_stretch)
        return result, html_path

    def regenerate_run_difference_map(self, output_dir, png_path, geomorphic=False,
                                      vmin=None, vmax=None, scaling="linear", show_sites=True):
        """Redraw a finished run's 2D difference map into `png_path` with a
        new colour range or scaling. `geomorphic` picks the uplift-removed
        difference (diff_geomorphic.tif) instead of the plain one (diff.tif).
        Returns the engine's result (the auto range when vmin/vmax are None),
        or False when the raster or target is missing."""
        if not (output_dir and png_path):
            return False
        diff_tif = os.path.join(output_dir, "diff_geomorphic.tif" if geomorphic else "diff.tif")
        if not os.path.exists(diff_tif):
            logger.error(f"Difference map: {diff_tif} not found")
            return False
        from app.engine.visualization import regenerate_2d_difference_map
        return regenerate_2d_difference_map(diff_tif, png_path, vmin=vmin, vmax=vmax,
                                            scaling=scaling, show_sites=show_sites)

    @staticmethod
    def _resolution_unit(crs):
        """Short unit for a CRS's cell size: "m", "ft", "US ft", "°", or ""
        when there is no CRS."""
        if not crs:
            return ""
        if crs.is_geographic:
            return "°"
        unit = (crs.linear_units or "").lower()
        if unit in ("metre", "meter", "m"):
            return "m"
        if unit in ("foot", "international foot", "ft"):
            return "ft"
        if "survey foot" in unit:
            return "US ft"
        return unit if unit and unit != "unknown" else ""

    @staticmethod
    def _data_area_km2(src, valid_mask):
        """Ground area (km²) covered by the DEM's data cells, NoData excluded.
        Projected CRSs use the cell size in their own unit converted to
        metres; geographic CRSs use each row's latitude (a degree of
        longitude shrinks towards the poles). None when there is no CRS."""
        import numpy as np
        if not src.crs:
            return None
        res_x, res_y = abs(src.res[0]), abs(src.res[1])
        if src.crs.is_geographic:
            rows = np.arange(src.height)
            lat = src.transform.f + (rows + 0.5) * src.transform.e
            row_area = (res_x * 111320.0 * np.cos(np.radians(lat))) * (res_y * 110574.0)
            return float(np.sum(valid_mask.sum(axis=1) * row_area) / 1e6)
        try:
            to_m = float(src.crs.linear_units_factor[1])
        except Exception:  # CRS without a known linear unit
            return None
        return float(valid_mask.sum() * res_x * res_y * to_m * to_m / 1e6)

    def check_single_outlet(self, tiff_path):
        """How much of the DEM drains to one outlet, so the setup screen can
        say whether "One outlet" fits it (see engine/drainage_check.py).
        Returns the check's dict, or None if the DEM couldn't be checked.
        Slow-ish (a few seconds): call it off the UI thread."""
        if not tiff_path or not os.path.exists(tiff_path):
            return None
        try:
            from app.engine.drainage_check import check_single_outlet
            return check_single_outlet(tiff_path)
        except Exception as e:
            logger.error(f"Drainage check failed for {tiff_path}: {e}")
            return None

    def get_geotiff_info(self, tiff_path):
        """
        Reads summary metadata + elevation statistics from a DEM GeoTIFF so the
        UI can preview it before running. Returns a dict, or None if unreadable.
        "resolution_unit" is the CRS's unit for the cell size (see
        _resolution_unit), so the UI doesn't assume metres.
        Keeps rasterio/numpy out of the UI layer.
        """
        if not tiff_path or not os.path.exists(tiff_path):
            return None
        try:
            import rasterio
            import numpy as np

            with rasterio.open(tiff_path) as src:
                data = src.read(1).astype("float64")
                if src.nodata is not None:
                    data[data == src.nodata] = np.nan

                valid_mask = ~np.isnan(data)
                valid = data[valid_mask]
                area_km2 = self._data_area_km2(src, valid_mask)
                res_x, res_y = src.res  # pixels aren't guaranteed square -- report both

                # Prefer a compact "EPSG:xxxx" code. Some DEMs only embed a full
                # WKT projection string; resolve it to its EPSG code, else fall
                # back to the human-readable CRS name (never the raw WKT blob).
                crs = "Unknown"
                if src.crs:
                    epsg = src.crs.to_epsg()
                    if epsg:
                        crs = f"EPSG:{epsg}"
                    else:
                        crs = src.crs.to_dict().get("proj") or src.crs.to_string()

                return {
                    "width": src.width,
                    "height": src.height,
                    "resolution": round(float(res_x), 4),
                    "resolution_y": round(float(res_y), 4),
                    "resolution_unit": self._resolution_unit(src.crs),
                    "crs": crs,
                    "min_elev": round(float(np.min(valid)), 2) if valid.size else None,
                    "max_elev": round(float(np.max(valid)), 2) if valid.size else None,
                    "mean_elev": round(float(np.mean(valid)), 2) if valid.size else None,
                    "nodata": src.nodata,
                    "area_km2": round(area_km2, 3) if area_km2 is not None else None,
                }
        except Exception as e:
            logger.error(f"Error reading GeoTIFF info: {e}")
            return None
