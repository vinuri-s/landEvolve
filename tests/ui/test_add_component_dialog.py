from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QWidget

from app.controllers.component_controller import ComponentController
from app.ui.views.dialogs.add_component import AddComponentDlg

# Tests in TestEachComponent take a `component` argument, so they run once for
# every process in the database (see pytest_generate_tests in conftest.py).


def make_dialog(qtbot, component, **kwargs):
    dialog = AddComponentDlg(component, **kwargs)
    qtbot.addWidget(dialog)
    return dialog


def submit(qtbot, dialog):
    """Clicks Add and returns the values the dialog sent."""
    with qtbot.waitSignal(dialog.component_added, timeout=1000) as blocker:
        qtbot.mouseClick(dialog.add_btn, Qt.MouseButton.LeftButton)
    return blocker.args[1]


class TestEachComponent:
    def test_builds_with_title_and_one_form(self, qtbot, component):
        dialog = make_dialog(qtbot, component)
        assert dialog.windowTitle() == ComponentController.display_name(component)
        assert dialog.add_btn.text() == "Add"
        assert dialog.dynamic_form is not None
        assert dialog.params_layout.count() == 1

    def test_add_sends_values_and_closes(self, qtbot, component):
        dialog = make_dialog(qtbot, component)
        values = submit(qtbot, dialog)
        assert isinstance(values, dict)
        assert dialog.result() == QDialog.DialogCode.Accepted

    def test_edit_reopens_with_the_same_values(self, qtbot, component):
        values = submit(qtbot, make_dialog(qtbot, component))
        edit = make_dialog(qtbot, component, initial_params=values)
        assert edit.windowTitle().startswith("Edit ")
        assert edit.add_btn.text() == "Update"
        assert edit.dynamic_form.get_form_data() == values

    def test_reloading_does_not_stack_forms(self, qtbot, component):
        dialog = make_dialog(qtbot, component)
        dialog.load_component_data(component)
        QApplication.processEvents()
        assert dialog.params_layout.count() == 1

    def test_escape_cancels(self, qtbot, component):
        dialog = make_dialog(qtbot, component)
        dialog.show()
        qtbot.waitExposed(dialog)
        qtbot.keyClick(dialog, Qt.Key.Key_Escape)
        assert dialog.result() == QDialog.DialogCode.Rejected
        assert not dialog.isVisible()

    def test_cursor_starts_in_the_form(self, qtbot, component):
        dialog = make_dialog(qtbot, component)
        dialog.show()
        qtbot.waitExposed(dialog)
        dialog.activateWindow()
        qtbot.waitUntil(lambda: QApplication.focusWidget() is not None, timeout=1000)
        focused = QApplication.focusWidget()
        assert dialog.dynamic_form.isAncestorOf(focused), type(focused).__name__

    def test_database_sessions_released_on_close(self, qtbot, component, monkeypatch):
        dialog = make_dialog(qtbot, component)
        closed = []
        monkeypatch.setattr(dialog.controller, "close", lambda: closed.append(True))
        dialog.reject()
        assert closed


def test_uses_a_standard_button_box_with_add_as_default(qtbot, first_component):
    dialog = make_dialog(qtbot, first_component)
    assert isinstance(dialog.add_btn.parent(), QDialogButtonBox)
    dialog.show()
    qtbot.waitExposed(dialog)
    assert dialog.add_btn.isDefault()


def test_opens_as_a_child_of_its_parent(qtbot, first_component):
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = AddComponentDlg(first_component, parent=parent)
    assert dialog.parent() is parent
    assert dialog.isWindow()
