from PyQt6 import QtCore
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget


def make_info_icon(tooltip_text: str) -> QLabel:
    """A tiny 'ⓘ' badge that shows `tooltip_text` on hover -- used next to a
    label so there's a visible hint that more explanation is available,
    instead of relying on the user to discover a tooltip on plain text."""
    icon = QLabel("ⓘ")
    icon.setToolTip(tooltip_text)
    icon.setCursor(QtCore.Qt.CursorShape.WhatsThisCursor)
    icon.setStyleSheet("color: #8a8a8a; font-size: 12px;")
    icon.setFixedWidth(14)
    return icon


def make_label_with_info(text: str, tooltip_text: str) -> QWidget:
    """A form-row label followed by an info icon, wrapped in one widget so it
    can be passed straight to QFormLayout.addRow()."""
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.addWidget(QLabel(text))
    layout.addWidget(make_info_icon(tooltip_text))
    return container
