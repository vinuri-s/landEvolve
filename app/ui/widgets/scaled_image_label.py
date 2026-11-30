from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import QLabel, QSizePolicy


class ScaledImageLabel(QLabel):
    """A label that shows a picture as large as it fits, without stretching it.

    QLabel.setScaledContents(True) fills the label but ignores the picture's
    shape, so it looks squashed or stretched whenever the label's shape
    differs. This keeps the original picture and rescales a copy, keeping its
    aspect ratio, every time the label is resized.

    `corner_radius` (in pixels) rounds the picture's corners.
    """

    def __init__(self, parent=None, corner_radius: int = 0):
        super().__init__(parent)
        self._source = QPixmap()
        self._corner_radius = corner_radius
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

    def paintEvent(self, event):
        shown = self.pixmap()
        if not self._corner_radius or shown is None or shown.isNull():
            super().paintEvent(event)
            return
        # Draw the picture ourselves, clipped to a rounded rectangle.
        x = (self.width() - shown.width()) / 2
        y = (self.height() - shown.height()) / 2
        path = QPainterPath()
        path.addRoundedRect(QRectF(x, y, shown.width(), shown.height()),
                            self._corner_radius, self._corner_radius)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(path)
        painter.drawPixmap(int(x), int(y), shown)

    def _rescale(self):
        if self._source.isNull() or self.width() <= 0 or self.height() <= 0:
            return
        self.setPixmap(self._source.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))
