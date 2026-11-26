from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QSizePolicy

from app.ui.widgets.scaled_image_label import ScaledImageLabel


def wide_pixmap():
    """A 2:1 picture."""
    pixmap = QPixmap(400, 200)
    pixmap.fill(QColor("red"))
    return pixmap


def make_label(qtbot):
    label = ScaledImageLabel()
    qtbot.addWidget(label)
    return label


def test_keeps_aspect_ratio_in_a_tall_label(qtbot):
    label = make_label(qtbot)
    label.resize(300, 600)
    label.set_source_pixmap(wide_pixmap())
    assert (label.pixmap().width(), label.pixmap().height()) == (300, 150)


def test_rescales_when_resized(qtbot):
    label = make_label(qtbot)
    label.resize(200, 200)
    label.set_source_pixmap(wide_pixmap())
    label.show()  # Qt only delivers resize events to shown widgets
    qtbot.waitExposed(label)
    label.resize(800, 800)
    assert (label.pixmap().width(), label.pixmap().height()) == (800, 400)


def test_can_shrink_below_picture_size(qtbot):
    label = make_label(qtbot)
    label.set_source_pixmap(wide_pixmap())
    policy = label.sizePolicy()
    assert policy.horizontalPolicy() == QSizePolicy.Policy.Ignored
    assert policy.verticalPolicy() == QSizePolicy.Policy.Ignored
