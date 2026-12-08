"""Headline-numbers line shown in the results window's bottom bar.

Gives a reader the answer to "how much changed?" in plain words before they
open any map: volume of material removed and laid down, the deepest lowering
of the ground, and how much of the area eroded / stayed stable / received
sediment (the same classes as the Erosion / Deposition Map).
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QSizePolicy

from app.core.constants import SummaryBannerConsts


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


# Marker colours for the removed / laid-down dots. Mid-tone red and blue that
# stay readable on both the light (#F0F0F0) and dark (#353535) theme
# backgrounds; all other text uses the theme's own text colour.
ERODED_COLOUR = "#d6604d"
DEPOSITED_COLOUR = "#4393c3"


class SummaryBanner(QLabel):
    """One slim line of headline numbers for the results window's bottom bar.

    Built from the runner's ``summary`` dict. It takes no canvas height (it
    sits beside the Close button) and inherits the theme's text and
    background colours, so it reads in both light and dark mode. Hover for
    what each number means.
    """

    def __init__(self, summary, parent=None):
        super().__init__(parent)
        years = summary.get("period_years", 0)
        area = summary.get("area_km2", 0)
        eroded = format_volume(summary.get("eroded_volume_m3", 0))
        deposited = format_volume(summary.get("deposited_volume_m3", 0))
        deepest = format_depth(summary.get("max_lowering_m", 0))
        pct_e = summary.get("pct_eroding", 0)
        pct_d = summary.get("pct_depositing", 0)
        pct_s = summary.get("pct_stable", 0)
        stable_t = format_depth(summary.get("stable_threshold_m", 0))

        dot = "<span style='color:{c}'>&#9679;</span>"
        sep = "&nbsp;&middot;&nbsp;"
        area_txt = f"{area:,.0f}" if area >= 10 else f"{area:,.1f}"
        self.setText(SummaryBannerConsts.LINE.format(
            years=years, area=area_txt, sep=sep, eroded=eroded, deposited=deposited,
            deepest=deepest, pct_e=pct_e, pct_d=pct_d,
            eroded_dot=dot.format(c=ERODED_COLOUR),
            deposited_dot=dot.format(c=DEPOSITED_COLOUR),
        ))
        self.setTextFormat(Qt.TextFormat.RichText)
        # Centred between the bottom-bar buttons. Only the font size is set
        # here, so text and background still come from the theme.
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("font-size: 14px;")

        values = dict(years=years, area=area, eroded=eroded, deposited=deposited,
                      deepest=deepest, pct_e=pct_e, pct_d=pct_d, pct_s=pct_s,
                      stable_t=stable_t)
        tip = [line.format(**values) for line in SummaryBannerConsts.TIP_LINES]
        if summary.get("uplift_removed"):
            tip.append(SummaryBannerConsts.TIP_UPLIFT_REMOVED)
        self.setToolTip("\n".join(tip))
        # Never force the window wider: if space runs out the line is cut,
        # and the full numbers stay available in the tooltip.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
