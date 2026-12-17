"""The Site Impact map, drawn live so it can answer the table: click a site
and the map zooms to it and flashes its outline; click one of its numbers
and the map marks where that happened (the spot of the deepest lowering,
the cells that lost soil, ...)."""
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.path import Path
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from app.core.constants import SimulationResultsWindowConsts as C
from app.engine.feature_tracker import draw_sites_map

# Highlights are yellow: not a colour the change map uses for anything.
HIGHLIGHT = "#ffd400"
FLASHES = 6            # on/off steps of a flash
FLASH_MS = 220


class SiteMapView(QWidget):
    def __init__(self, change, hillshade, cell_size, outlines, threshold, parent=None):
        super().__init__(parent)
        self.change = np.asarray(change, dtype=float)
        self.shape = self.change.shape
        self.outlines = outlines or []
        self.threshold = float(threshold)
        self._highlight = []          # artists of the current highlight
        self._flash_left = 0
        self._drag = None

        self.figure = Figure(figsize=(8, 6))
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.ax = self.figure.add_subplot(111)
        self.site_artists = draw_sites_map(self.figure, self.ax, self.change, hillshade,
                                           self.shape, cell_size, self.outlines, self.threshold)
        self.figure.tight_layout()
        self._full = (self.ax.get_xlim(), self.ax.get_ylim())

        self.chk_sites = QCheckBox(C.CHK_SHOW_SITES)
        self.chk_sites.setChecked(True)
        self.chk_sites.toggled.connect(self.set_sites_visible)
        self.btn_whole = QPushButton(C.BTN_WHOLE_MAP)
        self.btn_whole.clicked.connect(self.show_whole_map)
        bar = QHBoxLayout()
        bar.addWidget(self.chk_sites)
        bar.addStretch()
        bar.addWidget(self.btn_whole)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.canvas, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(FLASH_MS)
        self._timer.timeout.connect(self._flash_step)

        self.canvas.mpl_connect("scroll_event", self._on_scroll)
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("motion_notify_event", self._on_motion)
        self.canvas.mpl_connect("button_release_event", self._on_release)

    # ------------------------------------------------------------------
    def set_sites_visible(self, visible):
        for a in self.site_artists:
            a.set_visible(visible)
        self.canvas.draw_idle()

    def show_whole_map(self):
        self._clear_highlight()
        self.ax.set_xlim(self._full[0])
        self.ax.set_ylim(self._full[1])
        self.canvas.draw_idle()

    def show_site(self, i):
        """Zooms to site i (0-based) and flashes its outline."""
        rings = self._rings(i)
        if not rings:
            return
        self._clear_highlight()
        self._zoom_to(rings)
        for xs, ys in rings:
            self._highlight += self.ax.plot(xs, ys, color=HIGHLIGHT, linewidth=4, zorder=8)
        self._start_flash()

    def mark_spot(self, i, cell, label):
        """Zooms to site i and marks one grid cell [row, col] with a label."""
        rings = self._rings(i)
        self._clear_highlight()
        if rings:
            self._zoom_to(rings)
        if cell is None:
            self._note(C.SPOT_NONE.format(label))
            self._start_flash()
            return
        row, col = cell
        self._highlight.append(self.ax.scatter(
            [col], [row], s=420, facecolors="none", edgecolors=HIGHLIGHT, linewidths=3, zorder=9))
        self._highlight.append(self.ax.scatter(
            [col], [row], s=420, facecolors="none", edgecolors="#111111", linewidths=1, zorder=9))
        self._note(label, (col, row))
        self._start_flash()

    def mark_cells(self, i, which, label):
        """Zooms to site i and lights up its cells that lost soil ("lost"),
        gained sediment ("laid") or changed either way ("changed") by more
        than the threshold."""
        rings = self._rings(i)
        self._clear_highlight()
        if not rings:
            return
        self._zoom_to(rings)
        inside = self._inside(rings)
        d = self.change
        t = self.threshold
        picked = inside & {"lost": d <= -t, "laid": d >= t,
                           "changed": np.abs(d) >= t}[which]
        if not picked.any():
            self._note(C.SPOT_NONE.format(label))
            self._start_flash()
            return
        rgba = np.zeros(self.shape + (4,))
        rgba[picked] = (1.0, 0.83, 0.0, 0.85)
        self._highlight.append(self.ax.imshow(rgba, interpolation="nearest", zorder=7))
        self._note(label)
        self._start_flash()

    # ------------------------------------------------------------------
    def _rings(self, i):
        if 0 <= i < len(self.outlines):
            return [(np.asarray(xs, float), np.asarray(ys, float))
                    for xs, ys in self.outlines[i].get("rings") or []]
        return []

    def _inside(self, rings):
        rows, cols = np.mgrid[0:self.shape[0], 0:self.shape[1]]
        pts = np.column_stack([cols.ravel(), rows.ravel()])
        inside = np.zeros(pts.shape[0], dtype=bool)
        for xs, ys in rings:
            inside |= Path(np.column_stack([xs, ys])).contains_points(pts, radius=0.5)
        return inside.reshape(self.shape)

    def _zoom_to(self, rings):
        x0 = min(xs.min() for xs, _ in rings)
        x1 = max(xs.max() for xs, _ in rings)
        y0 = min(ys.min() for _, ys in rings)
        y1 = max(ys.max() for _, ys in rings)
        # The site plus its surroundings: at least as much again around it.
        pad = max(x1 - x0, y1 - y0, 20.0)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        half = (max(x1 - x0, y1 - y0) / 2) + pad
        self.ax.set_xlim(cx - half, cx + half)
        self.ax.set_ylim(cy + half, cy - half)      # rows grow downwards

    def _note(self, text, at=None):
        if at is None:
            self._highlight.append(self.ax.text(
                0.5, 0.02, text, transform=self.ax.transAxes, ha="center", va="bottom",
                fontsize=10, zorder=10,
                bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=HIGHLIGHT, lw=2)))
        else:
            self._highlight.append(self.ax.annotate(
                text, at, xytext=(16, 16), textcoords="offset points", fontsize=10, zorder=10,
                bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=HIGHLIGHT, lw=2),
                arrowprops=dict(arrowstyle="-", color="#111111")))

    def _clear_highlight(self):
        self._timer.stop()
        for a in self._highlight:
            a.remove()
        self._highlight = []

    def _start_flash(self):
        self._flash_left = FLASHES
        self._timer.start()
        self.canvas.draw_idle()

    def _flash_step(self):
        self._flash_left -= 1
        on = self._flash_left % 2 == 0
        for a in self._highlight:
            a.set_visible(on)
        if self._flash_left <= 0:
            self._timer.stop()
            for a in self._highlight:      # and stay on afterwards
                a.set_visible(True)
        self.canvas.draw_idle()

    # ---- scroll to zoom, drag to move ----------------------------------
    def _on_scroll(self, event):
        if event.inaxes is not self.ax or event.xdata is None:
            return
        f = 0.8 if event.button == "up" else 1.25
        x0, x1 = self.ax.get_xlim()
        y0, y1 = self.ax.get_ylim()
        x, y = event.xdata, event.ydata
        self.ax.set_xlim(x + (x0 - x) * f, x + (x1 - x) * f)
        self.ax.set_ylim(y + (y0 - y) * f, y + (y1 - y) * f)
        self.canvas.draw_idle()

    def _on_press(self, event):
        if event.inaxes is self.ax and event.button == 1:
            self._drag = (event.x, event.y, self.ax.get_xlim(), self.ax.get_ylim())

    def _on_motion(self, event):
        if not self._drag or event.x is None:
            return
        x, y, xlim, ylim = self._drag
        box = self.ax.bbox
        dx = -(event.x - x) * (xlim[1] - xlim[0]) / box.width
        dy = -(event.y - y) * (ylim[1] - ylim[0]) / box.height
        self.ax.set_xlim(xlim[0] + dx, xlim[1] + dx)
        self.ax.set_ylim(ylim[0] + dy, ylim[1] + dy)
        self.canvas.draw_idle()

    def _on_release(self, event):
        self._drag = None
