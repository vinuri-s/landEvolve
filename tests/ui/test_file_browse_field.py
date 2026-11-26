from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QPushButton

from app.ui.widgets.file_browse_field import FileBrowseField


def make_field(qtbot, placeholder=""):
    field = FileBrowseField(placeholder)
    qtbot.addWidget(field)
    return field


def test_browse_button_emits_signal(qtbot):
    field = make_field(qtbot)
    with qtbot.waitSignal(field.browse_requested, timeout=1000):
        qtbot.mouseClick(field.findChild(QPushButton), Qt.MouseButton.LeftButton)


def test_box_is_read_only_with_placeholder(qtbot):
    field = make_field(qtbot, "Pick a file")
    assert field.line_edit.isReadOnly()
    assert field.line_edit.placeholderText() == "Pick a file"


def test_set_path_and_clear(qtbot):
    field = make_field(qtbot)
    field.set_path("C:/data/dem.tif")
    assert field.path() == "C:/data/dem.tif"
    field.clear()
    assert field.path() == ""
