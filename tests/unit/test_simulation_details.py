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
