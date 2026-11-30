from PyQt6.QtCore import Qt
from PyQt6.QtGui import QTextDocument
from PyQt6.QtWidgets import QLabel

from app.ui.views import home_window


def test_builds_with_title_and_image(qtbot):
    window = home_window.HomeWindow()
    qtbot.addWidget(window)
    assert window.windowTitle() == "LandEvolve"
    assert not window.image_label.pixmap().isNull()


def test_shows_the_intro_text_from_its_file(qtbot):
    window = home_window.HomeWindow()
    qtbot.addWidget(window)
    intro = next(label for label in window.findChildren(QLabel) if "landscape evolution model" in label.text())
    assert intro.textFormat() == Qt.TextFormat.RichText

    shown = QTextDocument()
    shown.setHtml(intro.text())
    assert shown.toPlainText().startswith("LandEvolve is a desktop")  # tags and comment not shown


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


def test_shows_a_card_for_each_feature(qtbot):
    from PyQt6.QtWidgets import QFrame
    from app.core.constants import HomeWindowConsts
    window = home_window.HomeWindow()
    qtbot.addWidget(window)
    cards = [f for f in window.findChildren(QFrame) if f.objectName() == "featureCard"]
    assert len(cards) == len(HomeWindowConsts.FEATURES)
