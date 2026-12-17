"""SimulationValidator turns the setup form's raw text into the settings for
a run, or shows a warning and returns None. Warnings are recorded by the
`warnings_shown` fixture instead of popping up."""
import pytest

from app.core.constants import ComponentDataKeys, SimulationParamKeys as Keys
from app.ui.validators.simulation_validator import SimulationValidator

PROCESS = {ComponentDataKeys.COMPONENT: "SpaceComponent", ComponentDataKeys.PARAMS: {"K": 1.0}}


@pytest.fixture
def valid_inputs(tmp_path):
    dem = tmp_path / "dem.tif"
    dem.write_bytes(b"")  # only its existence is checked
    return dict(
        parent_window=None,
        input_tiff_path=str(dem),
        output_dir=str(tmp_path / "out"),
        period_text="1000",
        time_step_text="10",
        simulation_number=3,
        components_list=[PROCESS],
    )


def validate(inputs, **changes):
    return SimulationValidator.validate_and_collect(**{**inputs, **changes})


def test_valid_inputs_give_full_settings(valid_inputs, warnings_shown):
    settings = validate(valid_inputs)
    assert settings[Keys.SIMULATION_PERIOD] == 1000.0
    assert settings[Keys.TIME_STEP] == 10.0
    assert settings[Keys.SIMULATION_NUMBER] == 3
    assert settings[Keys.SELECTED_COMPONENTS] == [PROCESS]
    assert settings[Keys.TRACK_FEATURE] is False
    assert settings[Keys.FEATURE_SHAPEFILE] is None
    assert warnings_shown == []


def test_keeps_the_output_folder_without_creating_it(valid_inputs, warnings_shown, tmp_path):
    # Creating the folder is SimulationWindow's job, once validation passes.
    settings = validate(valid_inputs)
    assert settings[Keys.OUTPUT_BASE_DIR] == str(tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("changes, title", [
    ({"input_tiff_path": None}, "Missing Data"),
    ({"input_tiff_path": "C:/does/not/exist.tif"}, "Invalid Input"),
    ({"output_dir": ""}, "Missing Data"),
    ({"period_text": "abc"}, "Invalid Input"),
    ({"period_text": "0"}, "Invalid Input"),
    ({"time_step_text": "-5"}, "Invalid Input"),
    ({"period_text": "inf"}, "Invalid Input"),
    ({"time_step_text": "nan"}, "Invalid Input"),
    ({"time_step_text": "2000"}, "Invalid Input"),
    ({"track_feature": True, "feature_shapefile": ""}, "Missing Data"),
], ids=["no-dem", "dem-missing", "no-output", "period-text", "period-zero",
        "negative-step", "period-inf", "step-nan", "step-longer-than-period",
        "tracking-without-shapefile"])
def test_bad_inputs_warn_and_stop(valid_inputs, warnings_shown, changes, title):
    assert validate(valid_inputs, **changes) is None
    assert [w[0] for w in warnings_shown] == [title]


def test_feature_tracking_keeps_the_threshold(valid_inputs, warnings_shown):
    settings = validate(valid_inputs, track_feature=True, feature_shapefile="river.shp",
                        first_effect_threshold_text="0.5")
    assert settings[Keys.FEATURE_SHAPEFILE] == "river.shp"
    assert settings[Keys.FIRST_EFFECT_THRESHOLD] == 0.5


def test_blank_threshold_means_automatic(valid_inputs, warnings_shown):
    settings = validate(valid_inputs, track_feature=True, feature_shapefile="river.shp",
                        first_effect_threshold_text="  ")
    assert Keys.FIRST_EFFECT_THRESHOLD not in settings
    assert warnings_shown == []


@pytest.mark.parametrize("text", ["abc", "0", "-1"])
def test_bad_threshold_falls_back_to_automatic_with_warning(valid_inputs, warnings_shown, text):
    settings = validate(valid_inputs, track_feature=True, feature_shapefile="river.shp",
                        first_effect_threshold_text=text)
    assert Keys.FIRST_EFFECT_THRESHOLD not in settings
    assert len(warnings_shown) == 1


def test_boundary_mode_defaults_to_catchment(valid_inputs, warnings_shown):
    from app.core.constants import BoundaryModes
    assert validate(valid_inputs)[Keys.BOUNDARY_MODE] == BoundaryModes.CATCHMENT
    assert validate(valid_inputs, open_edges=True)[Keys.BOUNDARY_MODE] == BoundaryModes.OPEN


@pytest.mark.parametrize("director", ["FlowDirectorMFD", "FlowDirectorDINF"])
def test_multi_direction_routing_is_stopped_before_the_run(valid_inputs, warnings_shown, director):
    flow = {ComponentDataKeys.COMPONENT: "FlowAccumulatorComponent",
            ComponentDataKeys.PARAMS: {"flow_director": director}}
    assert validate(valid_inputs, components_list=[flow, PROCESS]) is None
    assert [w[0] for w in warnings_shown] == ["Unsupported Flow Routing"]


def test_d8_routing_is_accepted(valid_inputs, warnings_shown):
    flow = {ComponentDataKeys.COMPONENT: "FlowAccumulatorComponent",
            ComponentDataKeys.PARAMS: {"flow_director": "FlowDirectorD8"}}
    assert validate(valid_inputs, components_list=[flow, PROCESS]) is not None
    assert warnings_shown == []
