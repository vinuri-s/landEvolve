from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QLabel, QSizePolicy


class ScaledImageLabel(QLabel):
    """A label that shows a picture as large as it fits, without stretching it.

    QLabel.setScaledContents(True) fills the label but ignores the picture's
    shape, so it looks squashed or stretched whenever the label's shape
    differs. This keeps the original picture and rescales a copy, keeping its
    aspect ratio, every time the label is resized.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Without this, a label holding a pixmap refuses to shrink below the
        # pixmap's size, which would stop the window from getting smaller.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def set_source_pixmap(self, pixmap: QPixmap):
        """Shows `pixmap`, scaled to fit the label."""
        self._source = pixmap
        self._rescale()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self):
        if self._source.isNull() or self.width() <= 0 or self.height() <= 0:
            return
        self.setPixmap(self._source.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))
