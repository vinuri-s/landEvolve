from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QGroupBox, QLabel, QVBoxLayout, QWidget,
)
from PyQt6.QtCore import Qt, pyqtSignal
from app.controllers.component_controller import ComponentController
from app.ui.widgets.dynamic_form import DynamicFormWidget
from app.core.constants import AddComponentDlgConsts

class AddComponentDlg(QDialog):
    """A focused dialog for entering/editing one already-known component's
    param values. The caller (SimulationWindow) picks the component type
    beforehand via ComponentTypePickerDialog; this dialog never chooses the
    type itself.
    """
    component_added = pyqtSignal(object, dict)

    def __init__(self, component, initial_params=None, parent=None):
        # With a parent, the dialog opens centred over that window and doesn't
        # get a taskbar entry of its own.
        super().__init__(parent)
        self._build_ui()
        self.controller = ComponentController()

        self.selected_component = component
        self.initial_params = initial_params
        self.dynamic_form = None

        display_name = ComponentController.display_name(component)
        is_edit = initial_params is not None
        if is_edit:
            self.setWindowTitle(f"Edit {display_name}")
            self.add_btn.setText(AddComponentDlgConsts.BTN_UPDATE)
        else:
            self.setWindowTitle(display_name)

        self.description_label.setText(component.description or AddComponentDlgConsts.LBL_NO_DESCRIPTION)
        self.load_component_data(component, initial_params)
        self.setup_connections()
        self._focus_first_field()

    def _build_ui(self):
        """Description at the top, the parameter form in the middle (filled
        in by load_component_data), and Add/Cancel at the bottom right."""
        self.resize(520, 480)
        self.setMinimumSize(480, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        self.description_label = QLabel()
        self.description_label.setWordWrap(True)
        self.description_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.description_label)

        params_group = QGroupBox("Parameter Values")
        self.params_layout = QVBoxLayout(params_group)
        layout.addWidget(params_group, 1)

        # QDialogButtonBox puts Add/Cancel in each platform's usual order
        # (e.g. Cancel first on macOS) and makes Add the Enter-key default.
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.add_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        self.add_btn.setText(AddComponentDlgConsts.BTN_ADD)
        self.cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(self.button_box)

    def setup_connections(self):
        self.button_box.accepted.connect(self.add_component)
        self.button_box.rejected.connect(self.reject)
        # `finished` fires on accept/reject/close alike (unlike closeEvent,
        # which accept()/reject() don't trigger), so this is the one place
        # that reliably runs to release the DB session(s) this dialog opened
        # -- one for self.controller, and (when the component is Vegetation
        # or Litho) one more for the embedded config widget's own controller.
        self.finished.connect(self._release_controllers)

    def _release_controllers(self):
        self.controller.close()
        nested_controller = getattr(self.dynamic_form, "controller", None)
        if nested_controller is not None:
            nested_controller.close()

    def add_component(self):
        form_data = {}
        if self.dynamic_form and hasattr(self.dynamic_form, "get_form_data"):
            form_data = self.dynamic_form.get_form_data()

        self.component_added.emit(self.selected_component, form_data)
        self.accept()

    def load_component_data(self, selected_component, params=None):
        # Clear any form shown earlier so this can safely be called again.
        while self.params_layout.count():
            child = self.params_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        if selected_component.name == "VegetationComponent":
            self._render_vegetation_form(params)
        elif selected_component.name == "LithoLayersComponent":
            self._render_lithology_form(params)
        elif hasattr(selected_component, "params") and selected_component.params:
            config = self.controller.get_dynamic_form_config(selected_component.params)
            self.render_dynamic_form(config, params)

    def _render_lithology_form(self, params=None):
        from app.ui.widgets.lithology_config_widget import LithologyConfigWidget
        self._show_form(LithologyConfigWidget(parent=self), params)

    def _render_vegetation_form(self, params=None):
        from app.ui.widgets.vegetation_config_widget import VegetationConfigWidget
        self._show_form(VegetationConfigWidget(parent=self), params)

    def render_dynamic_form(self, config, params=None):
        self._show_form(DynamicFormWidget(config, parent=self), params)

    def _show_form(self, form, params=None):
        """Puts `form` in the Parameter Values box, pre-filled with `params`
        when editing an existing component."""
        self.dynamic_form = form
        if params:
            form.set_form_data(params)
        self.params_layout.addWidget(form)

    def _focus_first_field(self):
        """Puts the cursor in the first input of the form, so the user can
        start typing straight away instead of landing on the Add button."""
        if self.dynamic_form is None:
            return
        for widget in self.dynamic_form.findChildren(QWidget):
            if widget.focusPolicy() & Qt.FocusPolicy.TabFocus and widget.isEnabled():
                widget.setFocus()
                return
