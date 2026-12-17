from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QToolButton, QWidget


class FileBrowseField(QWidget):
    """A read-only path box with a "Browse..." button beside it.

    The field doesn't open a file dialog itself, because each use needs a
    different one (a GeoTIFF, a shapefile, a folder). The owner connects
    `browse_requested`, opens the dialog it needs, then calls set_path()
    with the chosen path.
    """

    browse_requested = pyqtSignal()
    # Only with clearable=True: the user removed the chosen file with the ✕.
    cleared = pyqtSignal()

    def __init__(self, placeholder: str = "", parent=None, clearable: bool = False):
        super().__init__(parent)

        self.line_edit = QLineEdit()
        self.line_edit.setPlaceholderText(placeholder)
        self.line_edit.setReadOnly(True)

        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self.browse_requested)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line_edit)
        # For optional files: a ✕ to remove the choice, there only while a
        # file is chosen.
        self.clear_btn = None
        if clearable:
            self.clear_btn = QToolButton()
            self.clear_btn.setText("✕")
            self.clear_btn.setToolTip("Remove this file")
            self.clear_btn.setAutoRaise(True)
            self.clear_btn.hide()
            self.clear_btn.clicked.connect(self._on_clear_clicked)
            layout.addWidget(self.clear_btn)
        layout.addWidget(browse_btn)

    def path(self) -> str:
        """The path currently shown, or "" if nothing has been chosen."""
        return self.line_edit.text()

    def set_path(self, path: str):
        """Shows `path` in the box."""
        self.line_edit.setText(path)
        if self.clear_btn is not None:
            self.clear_btn.setVisible(bool(path))

    def clear(self):
        """Empties the box."""
        self.line_edit.clear()
        if self.clear_btn is not None:
            self.clear_btn.hide()

    def _on_clear_clicked(self):
        self.clear()
        self.cleared.emit()
