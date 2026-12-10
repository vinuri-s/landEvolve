"""The erosion/deposition animation uses one colour range for every frame,
taken from the final change, so its last frame matches the 2D difference map."""
import numpy as np

from app.engine.io import symmetric_limit
from app.engine.visualization import generate_sediment_timeline_html


def test_animation_range_matches_the_final_difference_map(tmp_path):
    rng = np.random.default_rng(0)
    shape = (30, 40)
    final = rng.normal(0.0, 2.0, shape)
    # Change grows over the run: early frames are close to zero.
    snapshots = [final * f for f in (0.0, 0.1, 0.3, 0.6, 1.0)]
    scale = generate_sediment_timeline_html(
        snapshots, [0, 10, 20, 30, 40], shape, str(tmp_path / "timeline.html"))
    assert scale == symmetric_limit(final)
    # Pooling every frame would have given a narrower range.
    assert symmetric_limit(np.concatenate([s.ravel() for s in snapshots])) < scale


def test_change_views_say_what_the_colour_scale_covers(tmp_path):
    from app.engine.io import range_note
    assert range_note(1.473) == ("Colour scale ±1.47 m: fits 99% of the map. "
                                 "The few places that changed more show in the darkest colour.")
    assert "set by you" in range_note(3.0, auto=False)

    shape = (20, 20)
    final = np.linspace(-2.0, 2.0, 400).reshape(shape)
    html = tmp_path / "timeline.html"
    generate_sediment_timeline_html([final * 0, final], [0, 10], shape, str(html))
    assert "fits 99% of the map by the end of the run" in html.read_text(encoding="utf-8")


def test_a_logarithmic_map_says_so():
    from app.engine.io import range_note
    assert "Logarithmic" in range_note(1.0, log=True)
    assert "Logarithmic" not in range_note(1.0)
