"""The 3D view sets the height stretch itself: there is no control for it,
and builds ask for the automatic stretch."""
from app.ui.widgets.visualization_tabs.three_d_window import ThreeDView


def test_height_stretch_is_automatic_with_no_control(qtbot, monkeypatch):
    view = ThreeDView()
    qtbot.addWidget(view)
    assert not hasattr(view, "combo_stretch")

    calls = []

    class Worker:
        def __init__(self, fn, *args, **kwargs):
            calls.append(kwargs)
            self.done = self.failed = type("S", (), {"connect": lambda *a: None})()

        def start(self):
            pass

        def isRunning(self):
            return False

    monkeypatch.setattr("app.ui.workers.TaskWorker", Worker)
    view._output_dir, view._controller = "run", type("C", (), {"generate_3d_for_run": None})()
    view._regenerate_and_reload(-0.5, 0.5)
    assert "height_stretch" not in calls[-1]          # engine default: automatic
