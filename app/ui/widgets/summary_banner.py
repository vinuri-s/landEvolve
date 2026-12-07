"""Headline-numbers banner shown above the results tabs.

Gives a reader the answer to "how much changed?" in plain words before they
open any map: volume of material removed and laid down, the deepest lowering
of the ground, and how much of the area eroded / stayed stable / received
sediment (the same classes as the Erosion / Deposition Map).
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


def format_volume(m3):
    """Human-friendly volume: '1.2 million m³', '45,300 m³', '820 m³'."""
    m3 = abs(float(m3))
    if m3 >= 1e9:
        return f"{m3 / 1e9:.1f} billion m³"
    if m3 >= 1e6:
        return f"{m3 / 1e6:.1f} million m³"
    if m3 >= 1e4:
        return f"{m3:,.0f} m³"
    if m3 >= 10:
        return f"{m3:,.0f} m³"
    return f"{m3:.1f} m³"


def format_depth(m):
    m = abs(float(m))
    if m >= 10:
        return f"{m:.0f} m"
    if m >= 1:
        return f"{m:.1f} m"
    if m >= 0.01:
        return f"{m * 100:.0f} cm"
    return f"{m * 1000:.1f} mm"


def _card(value, label, tooltip, accent):
    frame = QFrame()
    frame.setObjectName("summaryCard")
    frame.setStyleSheet(
        "QFrame#summaryCard { background: #ffffff; border: 1px solid #cfcfcf;"
        f" border-left: 5px solid {accent}; border-radius: 4px; }}"
    )
    frame.setToolTip(tooltip)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(10, 6, 10, 6)
    lay.setSpacing(1)
    v = QLabel(value)
    v.setStyleSheet("font-size: 17px; font-weight: bold; color: #222; border: none;")
    lab = QLabel(label)
    lab.setStyleSheet("font-size: 11px; color: #555; border: none;")
    lab.setWordWrap(True)
    lay.addWidget(v)
    lay.addWidget(lab)
    return frame


class SummaryBanner(QWidget):
    """Row of headline cards built from the runner's ``summary`` dict."""

    def __init__(self, summary, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(8)

        years = summary.get("period_years", 0)
        area = summary.get("area_km2", 0)
        intro = QLabel(f"<b>In {years:g} years</b><br>"
                       f"<span style='color:#555'>across {area:,.1f} km²</span>")
        intro.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        intro.setStyleSheet("font-size: 13px; padding-right: 6px;")
        lay.addWidget(intro)

        lay.addWidget(_card(
            format_volume(summary.get("eroded_volume_m3", 0)),
            "of material removed (eroded)",
            "Total volume of ground lost from every cell that was lowered.",
            "#b2182b"))
        lay.addWidget(_card(
            format_volume(summary.get("deposited_volume_m3", 0)),
            "of sediment laid down (deposited)",
            "Total volume added to every cell that was raised by sediment.",
            "#2166ac"))
        lay.addWidget(_card(
            format_depth(summary.get("max_lowering_m", 0)),
            "deepest lowering of the ground",
            "The biggest drop in ground height at any single spot "
            "(see the Profiles plot in Scientific Analysis).",
            "#7f0000"))
        stable_t = summary.get("stable_threshold_m", 0)
        lay.addWidget(_card(
            f"{summary.get('pct_eroding', 0):.0f}% eroded · "
            f"{summary.get('pct_depositing', 0):.0f}% gained",
            f"of the area — {summary.get('pct_stable', 0):.0f}% stayed stable "
            f"(changed less than {format_depth(stable_t)})",
            "Share of the area in each class of the Erosion / Deposition Map.",
            "#666666"))
        if summary.get("uplift_removed"):
            note = QLabel("Tectonic uplift\nexcluded")
            note.setStyleSheet("font-size: 10px; color: #777;")
            lay.addWidget(note)
        lay.addStretch()
