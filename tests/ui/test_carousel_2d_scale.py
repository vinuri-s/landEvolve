"""The 2D difference map's scale: turning on the logarithmic scale keeps the
automatic range unless the user applied their own, so the caption only says
"set by you" when they did."""
from app.core.constants import SimulationResultKeys
from app.ui.widgets.visualization_tabs.carousel_2d import Carousel2DWidget


class FakeController:
    def __init__(self):
        self.calls = []

    def regenerate_run_difference_map(self, output_dir, png, geomorphic=False,
                                      vmin=None, vmax=None, scaling="linear"):
        self.calls.append((vmin, vmax, scaling))
        return 1.47 if vmin is None else abs(vmin)


def make(qtbot, tmp_path):
    controller = FakeController()
    widget = Carousel2DWidget({SimulationResultKeys.OUTPUT_DIR: str(tmp_path),
                               SimulationResultKeys.CHANGE_PLOT: str(tmp_path / "diff.png"),
                               SimulationResultKeys.DIFF_MAX: 1.47}, controller=controller)
    qtbot.addWidget(widget)
    return widget, controller


def test_log_scale_keeps_the_automatic_range(qtbot, tmp_path):
    widget, controller = make(qtbot, tmp_path)
    widget.chk_symlog.setChecked(True)
    assert controller.calls[-1] == (None, None, "symlog")


def test_log_scale_keeps_a_range_the_user_applied(qtbot, tmp_path):
    widget, controller = make(qtbot, tmp_path)
    widget.spin_scale.setValue(0.01)
    widget.apply_custom_scale()
    widget.chk_symlog.setChecked(True)
    assert controller.calls[-1] == (-0.01, 0.01, "symlog")
    widget.chk_symlog.setChecked(False)
    assert controller.calls[-1] == (-0.01, 0.01, "linear")
    widget.reset_scale()
    widget.chk_symlog.setChecked(True)
    assert controller.calls[-1] == (None, None, "symlog")
