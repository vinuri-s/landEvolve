"""The "Settings used" text, shared by Run Details and simulation_details.txt."""
from app.core.constants import BoundaryModes, SimulationParamKeys as Keys
from app.core.logging.simulation_log import SimulationLogger


def details(sim_params, output_data=None):
    return SimulationLogger.get_formatted_details(sim_params, output_data or {})


def test_boundary_mode_uses_the_setup_screen_words():
    assert "Water Leaves Through: One outlet" in details({Keys.BOUNDARY_MODE: BoundaryModes.CATCHMENT})
    assert "Water Leaves Through: Every edge" in details({Keys.BOUNDARY_MODE: BoundaryModes.OPEN})


def test_feature_tracking_off():
    text = details({Keys.TRACK_FEATURE: False})
    assert "=== Feature Tracking ===\nOff" in text


def test_feature_tracking_on_with_first_effect():
    params = {Keys.TRACK_FEATURE: True, Keys.FEATURE_SHAPEFILE: "C:/data/river.shp",
              Keys.FIRST_EFFECT_THRESHOLD: 0.5}
    text = details(params, {"tracker_first_effect": {"detected": True, "time": 120.0,
                                                     "threshold": 0.5, "max_observed": 2.0}})
    assert "Feature Shapefile: river.shp" in text
    assert "First-Effect Threshold: 0.5 m" in text
    assert "First Affected: about 120 years into the run" in text


def test_feature_never_affected():
    params = {Keys.TRACK_FEATURE: True, Keys.FEATURE_SHAPEFILE: "river.shp",
              Keys.FIRST_EFFECT_THRESHOLD: 0.5}
    text = details(params, {"tracker_first_effect": {"detected": False, "threshold": 0.5,
                                                     "max_observed": 0.02}})
    assert "First Affected: never (largest change 0.02 m)" in text


def test_log_file_holds_the_same_settings(tmp_path):
    params = {Keys.BOUNDARY_MODE: BoundaryModes.OPEN, Keys.TRACK_FEATURE: False}
    assert SimulationLogger.save_log_file({"output_dir": str(tmp_path)}, params, {}, [])
    text = (tmp_path / "simulation_details.txt").read_text(encoding="utf-8")
    assert "Water Leaves Through: Every edge" in text
    assert "=== Feature Tracking ===" in text


def test_input_dem_section_has_path_cell_size_crs_and_area():
    out = {"grid_size": "582 × 417", "cell_size": (45.0, 45.0), "crs": "EPSG:2193 (NZTM)",
           "summary": {"area_km2": 291.31}, "time_steps": 10}
    text = details({Keys.INPUT_TIFF_PATH: "C:/data/basin.tif", Keys.SIMULATION_PERIOD: 100.0,
                    Keys.TIME_STEP: 10.0}, out)
    assert "File: C:/data/basin.tif" in text
    assert "Cell Size: 45 m" in text
    assert "Coordinate System: EPSG:2193 (NZTM)" in text
    assert "Area Simulated: 291.31 km²" in text
    assert "Duration: 100 years" in text and "Number of Time Steps: 10" in text


def test_log_file_summarises_results_and_condenses_steps(tmp_path):
    out = {"output_dir": str(tmp_path),
           "summary": {"eroded_volume_m3": 1234567.0, "deposited_volume_m3": 234567.0,
                       "net_loss_m3": 1000000.0, "max_lowering_m": 1.3, "max_raising_m": 0.6,
                       "pct_eroding": 57.0, "pct_stable": 41.0, "pct_depositing": 2.0,
                       "stable_threshold_m": 0.05}}
    log = ["[13:08:09] Loading DEM...", "[13:08:13] Step 0/3", "[13:08:16] Step 1/3",
           "[13:08:18] Step 2/3", "[13:08:32] Saving outputs..."]
    assert SimulationLogger.save_log_file(out, {}, {}, log)
    text = (tmp_path / "simulation_details.txt").read_text(encoding="utf-8")
    assert "Material Removed (eroded): 1,234,567 m³" in text
    assert "Washed Out of the Area (removed − laid down): 1,000,000 m³" in text
    assert "[13:08:13] Time steps 1–3 ran (13:08:13 to 13:08:18)" in text
    assert "Step 1/3" not in text and "Saving outputs" in text
    assert "SPACE REGIME" not in text and "Average RAM" not in text
