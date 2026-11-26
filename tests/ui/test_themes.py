from PyQt6.QtWidgets import QLabel

from app.ui.themes import ThemeManager, mark_secondary_text


def text_colour(qtbot, label):
    label.show()
    qtbot.waitExposed(label)
    return label.palette().color(label.foregroundRole()).name().lower()


def test_secondary_text_follows_dark_and_light_theme(qtbot):
    label = QLabel("hint")
    qtbot.addWidget(label)
    mark_secondary_text(label)
    assert text_colour(qtbot, label) == "#b5b5b5"
    try:
        ThemeManager().set_theme(ThemeManager.LIGHT)
        assert text_colour(qtbot, label) == "#555555"
    finally:
        ThemeManager().set_theme(ThemeManager.DARK)
