from PyQt6.QtCore import Qt

from app.ui.views import home_window


def test_builds_with_title_and_image(qtbot):
    window = home_window.HomeWindow()
    qtbot.addWidget(window)
    assert window.windowTitle() == "LandEvolve"
    assert not window.image_label.pixmap().isNull()


def test_image_keeps_its_proportions(qtbot):
    window = home_window.HomeWindow()
    qtbot.addWidget(window)
    window.showNormal()
    for size in ((1600, 700), (900, 1000)):
        window.resize(*size)
        qtbot.wait(20)
        shown = window.image_label.pixmap()
        source = window.image_label._source
        assert abs(shown.width() / shown.height() - source.width() / source.height()) < 0.02


def test_start_button_opens_setup_and_closes_home(qtbot, monkeypatch):
    opened = []

    class FakeSetupWindow:
        def __init__(self):
            opened.append(self)

        def show(self):
            pass

    monkeypatch.setattr(home_window, "SimulationWindow", FakeSetupWindow)
    window = home_window.HomeWindow()
    qtbot.addWidget(window)
    qtbot.mouseClick(window.start_simulation_btn, Qt.MouseButton.LeftButton)
    assert len(opened) == 1
    assert not window.isVisible()
