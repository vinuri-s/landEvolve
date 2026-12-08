from PyQt6.QtWidgets import QLabel

from app.core.constants import SimulationStatsDialogConsts
from app.ui.views.dialogs.simulation_stats_dialog import SimulationStatsDialog


def make_dialog(qtbot):
    stats = {"total_time": 65000, "peak_ram": 512.0, "final_ram": 400.0, "ram_readings": [100, 300]}
    dialog = SimulationStatsDialog(stats, {}, {})
    qtbot.addWidget(dialog)
    return dialog


def test_metric_names_are_bold_plain_text(qtbot):
    dialog = make_dialog(qtbot)
    names = {label.text(): label for label in dialog.findChildren(QLabel)}
    for text in (SimulationStatsDialogConsts.LBL_TOTAL_TIME, SimulationStatsDialogConsts.LBL_PEAK_RAM):
        assert "<" not in text
        assert names[text].font().bold()


def test_settings_include_boundary_and_feature_tracking(qtbot):
    from app.core.constants import BoundaryModes, SimulationParamKeys as Keys
    params = {Keys.BOUNDARY_MODE: BoundaryModes.OPEN, Keys.TRACK_FEATURE: True,
              Keys.FEATURE_SHAPEFILE: "river.shp", Keys.FIRST_EFFECT_THRESHOLD: 0.01}
    dialog = SimulationStatsDialog({}, params, {})
    qtbot.addWidget(dialog)
    text = dialog.details_text.toPlainText()
    assert "Water Leaves Through: Every edge" in text
    assert "Feature Shapefile: river.shp" in text
    assert "First-Effect Threshold: 0.01 m" in text


def test_shows_average_ram(qtbot):
    dialog = make_dialog(qtbot)
    assert "200.0 MB" in {label.text() for label in dialog.findChildren(QLabel)}
