"""The 2D difference map's scale: turning on the logarithmic scale keeps the
automatic range unless the user applied their own, so the caption only says
"set by you" when they did."""
from app.core.constants import SimulationResultKeys
from app.ui.widgets.visualization_tabs.carousel_2d import Carousel2DWidget


class FakeController:
    def __init__(self):
        self.calls = []

    def regenerate_run_difference_map(self, output_dir, png, geomorphic=False,
                                      vmin=None, vmax=None, scaling="linear", show_sites=True):
        self.calls.append((vmin, vmax, scaling))
        self.last = dict(png=png, show_sites=show_sites)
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


def test_sites_can_be_hidden_on_the_difference_map(qtbot, tmp_path):
    from app.engine.io import SITE_OUTLINES_FILE
    (tmp_path / SITE_OUTLINES_FILE).write_text("[]", encoding="utf-8")
    widget, controller = make(qtbot, tmp_path)
    assert not widget.chk_sites.isHidden() and widget.chk_sites.isChecked()

    widget.chk_sites.setChecked(False)
    # Drawn into a copy without sites; the run's own map keeps them.
    assert controller.last == dict(png=str(tmp_path / "diff_nosites.png"), show_sites=False)
    widget.chk_sites.setChecked(True)
    assert controller.last == dict(png=str(tmp_path / "diff.png"), show_sites=True)


def test_no_sites_tick_without_sites(qtbot, tmp_path):
    widget, _ = make(qtbot, tmp_path)
    assert widget.chk_sites.isHidden()
