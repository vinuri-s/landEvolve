from PyQt6.QtWidgets import QScrollArea, QLabel, QSizePolicy, QWidget, QHBoxLayout, QToolButton
from PyQt6.QtGui import QPixmap, QCursor
from PyQt6.QtCore import Qt, QPoint
from app.core.constants import ZoomableImageViewConsts


class ZoomControls(QWidget):
    """Three small view-control icons for a ZoomableImageView: zoom in, zoom
    out, fit to view. Text glyphs rather than image icons, so they follow the
    theme's text colour in light and dark mode."""

    def __init__(self, view, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        for glyph, tip, slot in (
            ("+", ZoomableImageViewConsts.TT_ZOOM_IN, view.zoom_in),
            ("−", ZoomableImageViewConsts.TT_ZOOM_OUT, view.zoom_out),
            ("⤢", ZoomableImageViewConsts.TT_FIT, view.fit_to_view),
        ):
            b = QToolButton()
            b.setText(glyph)
            b.setToolTip(tip)
            b.setFixedSize(30, 28)
            b.setStyleSheet("QToolButton { font-size: 16px; }")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(slot)
            lay.addWidget(b)


class ZoomableImageView(QScrollArea):
    """Image viewer that fits the panel by default, like a plain QLabel, but
    also supports Ctrl+wheel zoom and click-drag panning so a user can inspect
    a plot at native pixel resolution instead of only ever seeing it
    downsampled to the panel size.
    """

    _ZOOM_STEP = 1.15
    _MIN_ZOOM = 1.0    # 1.0 == fit-to-panel; can't zoom out past fit
    _MAX_ZOOM = 12.0   # cap so a huge source image can't be blown up absurdly

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setWidget(self._label)

        self._pixmap = None
        self._zoom = self._MIN_ZOOM
        self._panning = False
        self._pan_start = QPoint()
        self._scroll_start = QPoint()

    def load(self, path: str) -> bool:
        """Load an image from disk at fit-to-panel zoom. Returns False (and
        shows a placeholder message) if it is missing or can't be read."""
        pixmap = QPixmap(path) if path else QPixmap()
        if pixmap.isNull():
            self.set_placeholder(f"{ZoomableImageViewConsts.LBL_NOT_FOUND}{path}")
            return False
        self._pixmap = pixmap
        self._zoom = self._MIN_ZOOM
        self._render()
        return True

    def set_placeholder(self, text: str):
        self._pixmap = None
        self._label.setPixmap(QPixmap())
        self._label.setText(text)

    def has_image(self) -> bool:
        return self._pixmap is not None and not self._pixmap.isNull()

    def _fit_size(self):
        if not self.has_image():
            return None
        viewport = self.viewport().size()
        pm_size = self._pixmap.size()
        if pm_size.width() == 0 or pm_size.height() == 0:
            return None
        scale = min(viewport.width() / pm_size.width(),
                    viewport.height() / pm_size.height())
        # Fill the available panel by default (matches this app's original,
        # pre-zoom QLabel behavior) -- scale up as well as down. A source
        # image smaller than the panel (a fixed-size matplotlib PNG in a
        # large window) would otherwise render small with the rest of the
        # panel left blank. Ctrl+wheel still zooms further beyond this.
        if scale <= 0:
            scale = 1.0
        return pm_size * scale

    def _render(self):
        if not self.has_image():
            return
        fit = self._fit_size()
        if fit is None or fit.width() <= 0 or fit.height() <= 0:
            return
        target_w = max(1, int(fit.width() * self._zoom))
        target_h = max(1, int(fit.height() * self._zoom))
        scaled = self._pixmap.scaled(
            target_w, target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._label.setPixmap(scaled)
        self._label.resize(scaled.size())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and self.has_image():
            delta = event.angleDelta().y()
            factor = self._ZOOM_STEP if delta > 0 else 1.0 / self._ZOOM_STEP
            self._zoom = max(self._MIN_ZOOM, min(self._MAX_ZOOM, self._zoom * factor))
            self._render()
            event.accept()
        else:
            super().wheelEvent(event)

    def zoom_in(self):
        self._zoom_by(self._ZOOM_STEP ** 2)

    def zoom_out(self):
        self._zoom_by(1.0 / self._ZOOM_STEP ** 2)

    def _zoom_by(self, factor):
        if not self.has_image():
            return
        # Keep the point at the centre of the view in the centre after zooming.
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        cx = (h.value() + self.viewport().width() / 2) / max(1, self._label.width())
        cy = (v.value() + self.viewport().height() / 2) / max(1, self._label.height())
        self._zoom = max(self._MIN_ZOOM, min(self._MAX_ZOOM, self._zoom * factor))
        self._render()
        h.setValue(int(cx * self._label.width() - self.viewport().width() / 2))
        v.setValue(int(cy * self._label.height() - self.viewport().height() / 2))

    def fit_to_view(self):
        """Reset zoom so the whole image fits the panel."""
        self._zoom = self._MIN_ZOOM
        self._render()

    def mouseDoubleClickEvent(self, event):
        self.fit_to_view()
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._zoom > self._MIN_ZOOM:
            self._panning = True
            self._pan_start = event.pos()
            self._scroll_start = QPoint(self.horizontalScrollBar().value(),
                                         self.verticalScrollBar().value())
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._panning:
            delta = event.pos() - self._pan_start
            self.horizontalScrollBar().setValue(self._scroll_start.x() - delta.x())
            self.verticalScrollBar().setValue(self._scroll_start.y() - delta.y())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._panning:
            self._panning = False
            self.unsetCursor()
            event.accept()
        else:
            super().mouseReleaseEvent(event)
