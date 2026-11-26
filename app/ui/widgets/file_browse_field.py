from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget


class FileBrowseField(QWidget):
    """A read-only path box with a "Browse..." button beside it.

    The field doesn't open a file dialog itself, because each use needs a
    different one (a GeoTIFF, a shapefile, a folder). The owner connects
    `browse_requested`, opens the dialog it needs, then calls set_path()
    with the chosen path.
    """

    browse_requested = pyqtSignal()

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)

        self.line_edit = QLineEdit()
        self.line_edit.setPlaceholderText(placeholder)
        self.line_edit.setReadOnly(True)

        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self.browse_requested)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line_edit)
        layout.addWidget(browse_btn)

    def path(self) -> str:
        """The path currently shown, or "" if nothing has been chosen."""
        return self.line_edit.text()

    def set_path(self, path: str):
        """Shows `path` in the box."""
        self.line_edit.setText(path)

    def clear(self):
        """Empties the box."""
        self.line_edit.clear()
