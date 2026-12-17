"""3D height stretch: true scale unless the area is flat for its size, then
a gentle lift (at most 3x); the ground keeps its real proportions and the
caption says how heights are shown."""
import json
import re

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from app.engine.visualization import (auto_height_stretch, generate_3d_comparison_html,
                                      height_stretch_note)


@pytest.mark.parametrize("w, h, relief, expected", [
    (700, 1060, 785, 1.0),        # steep gully: true scale
    (18770, 26190, 1731, 1.5),    # Castle Hill basin
    (880, 880, 70, 1.5),          # low terraces
    (57600, 60600, 1693, 3.0),    # huge catchment: capped
    (500, 500, 0, 1.0),           # flat: nothing to stretch
])
def test_automatic_stretch(w, h, relief, expected):
    assert auto_height_stretch(w, h, relief) == expected


def test_caption_says_how_heights_are_shown():
    assert height_stretch_note(1.0, True) == "Heights shown at true scale"
    assert height_stretch_note(2.0, False) == ("Heights stretched 2× so the slopes are easier "
                                                "to see (chosen setting)")


def tif(path, z, cell):
    with rasterio.open(path, "w", driver="GTiff", height=z.shape[0], width=z.shape[1], count=1,
                       dtype="float64", crs="EPSG:2193",
                       transform=from_origin(1_500_000, 5_200_000, cell, cell)) as dst:
        dst.write(z, 1)
    return str(path)


def aspect(html):
    text = open(html, encoding="utf-8").read()
    return json.loads(re.search(r'"aspectratio":(\{[^}]*\})', text).group(1)), text


def test_3d_box_has_real_proportions_and_the_chosen_stretch(tmp_path):
    # 20 x 40 cells of 10 m (200 m x 400 m) with 100 m of relief.
    z = np.tile(np.linspace(0, 100, 20), (40, 1))
    a = tif(tmp_path / "a.tif", z, 10.0)
    html = str(tmp_path / "v.html")

    generate_3d_comparison_html(a, a, html)                    # automatic: true scale here
    box, text = aspect(html)
    assert box == pytest.approx({"x": 0.5, "y": 1.0, "z": 0.25})
    assert "Heights shown at true scale" in text

    generate_3d_comparison_html(a, a, html, height_stretch=2.0)
    box, text = aspect(html)
    assert box["z"] == pytest.approx(0.5)
    assert "stretched 2" in text and "(chosen setting)" in text
