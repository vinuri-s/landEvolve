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


def test_shows_average_ram(qtbot):
    dialog = make_dialog(qtbot)
    assert "200.0 MB" in {label.text() for label in dialog.findChildren(QLabel)}
