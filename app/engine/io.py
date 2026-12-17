import os

import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import SymLogNorm, LightSource, LinearSegmentedColormap, Normalize
import numpy as np

from app.core.logging.manager import LogManager
from app.engine.map_axes import apply_map_axes, draw_hillshade

logger = LogManager.get_logger("engine")

# Plain-language captions shared by the run's own plots and the 2D tab's
# interactive regeneration (visualization.regenerate_2d_difference_map), so a
# rescaled map never shows different wording than the original.
DIFF_SUBTITLE = ("How much the ground changed over the run: red = lowered (eroded), "
                 "blue = raised (sediment deposited)")
DIFF_SUBTITLE_WITH_UPLIFT = ("How much the ground changed over the run, including tectonic uplift: "
                             "red = lowered, blue = raised")
GEOMORPHIC_SUBTITLE = ("Erosion and deposition only (tectonic uplift removed): "
                       "red = lowered, blue = raised")


def is_auto_limit(limit, data):
    """True when a scale the user typed is the automatic one anyway (equal
    at the 2 decimals the app shows), so it's described as automatic."""
    return round(float(limit), 2) == round(symmetric_limit(data), 2)


def range_note(limit, auto=True, area="map", log=False):
    """One plain line saying what the colour scale of a change map covers,
    shown with every difference map, 3D change view and animation so the
    numbers on the colour bar aren't a mystery. `auto` is the automatic
    scale (symmetric_limit, which fits 99% of the cells); otherwise the
    user typed the value. `area` names what is shown ("map", "feature").
    `log` adds that the colours are on a logarithmic scale."""
    if auto:
        note = (f"Colour scale ±{limit:.2f} m: fits 99% of the {area}. "
                "The few places that changed more show in the darkest colour.")
    else:
        note = (f"Colour scale ±{limit:.2f} m (set by you). "
                "Places that changed more show in the darkest colour.")
    if log:
        note += ("\nLogarithmic: within that range, colours near zero are stretched so small changes show; "
                 "read the values from the colour bar.")
    return note


# Earth-tone elevation colormap (green lowland -> olive -> brown -> pale tan
# highland), used with hillshading in plot_topography so terrain reads like a
# natural aerial/satellite photo instead of matplotlib's default flat 'terrain'
# colormap (which tints low elevations blue, implying water on dry land).
_EARTH_CMAP = LinearSegmentedColormap.from_list(
    "earth_terrain",
    ["#1a4314", "#4a7c2c", "#a0a028", "#8b5a2b", "#d9c9a3"],
)


def titled(ax, main, sub=None, fontsize=14, sub_fontsize=9.5):
    """Bold title plus a small italic caption saying what the map shows."""
    ax.set_title(main, fontsize=fontsize, fontweight="bold", pad=(22 if sub else 12))
    if sub:
        ax.text(0.5, 1.0, sub, transform=ax.transAxes, ha="center", va="bottom",
                fontsize=sub_fontsize, color="0.40", style="italic")


# The run's sites (if any), as outlines in grid pixel coordinates, saved in
# the results folder so a redrawn map can show them too.
SITE_OUTLINES_FILE = "site_outlines.json"


def nosites_path(png_path):
    """Where the copy of a map without the sites is saved, e.g. mask.png ->
    mask_nosites.png. The map itself always keeps them."""
    root, ext = os.path.splitext(png_path)
    return f"{root}_nosites{ext}"


def load_site_outlines(folder):
    """The sites saved by a run in `folder`, or None."""
    import json
    path = os.path.join(folder, SITE_OUTLINES_FILE)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f) or None
    except (OSError, ValueError) as e:
        logger.warning(f"Couldn't read {path}: {e}")
        return None


# Sites are drawn in neutral black with a thin white edge, so they read on
# red, blue and grey without looking like erosion or deposition.
SITE_LINE = "#111111"
SITE_HALO = "white"


def draw_site_outlines(ax, sites):
    """The user's sites on a map drawn with imshow: a thin outline and a
    small numbered badge just outside each one (numbers match the Site
    Impact table), so nothing covers the change inside. `sites` is a list
    of {"n", "name", "rings": [[xs, ys], ...]} in pixel coordinates.
    Returns the artists drawn, so a live map can show or hide them."""
    artists = []
    if not sites:
        return artists
    for site in sites:
        colour = SITE_LINE
        rings = site.get("rings") or []
        for xs, ys in rings:
            artists += ax.plot(xs, ys, color=SITE_HALO, linewidth=2.4, alpha=0.9)
            artists += ax.plot(xs, ys, color=colour, linewidth=1.2)
        if rings:
            all_x = np.concatenate([np.asarray(r[0], dtype=float) for r in rings])
            all_y = np.concatenate([np.asarray(r[1], dtype=float) for r in rings])
            artists.append(ax.annotate(
                str(site["n"]), (float(all_x.max()), float(all_y.min())),
                xytext=(7, 7), textcoords="offset points", ha="center", va="center",
                fontsize=8, fontweight="bold", color="white",
                bbox=dict(boxstyle="circle,pad=0.25", fc=colour, ec=SITE_HALO, lw=1),
                annotation_clip=False))
    return artists


def symmetric_limit(data, percentile=99.0, default=1.0):
    """Half-width L of a symmetric (-L, +L) colour scale for change data: the
    given percentile of |change| over the finite cells. Falls back to
    `default` when there are no finite cells or the change is all zero, so
    every 2D, 3D and timeline view of the same data uses the same rule."""
    a = np.abs(np.asarray(data, dtype=float))
    a = a[np.isfinite(a)]
    if a.size == 0:
        return float(default)
    limit = float(np.percentile(a, percentile))
    return limit if np.isfinite(limit) and limit > 0 else float(default)


def save_geotiff(filename, data, reference_tif):
    """Save a 2D numpy array as a GeoTIFF using spatial metadata from an input DEM."""
    try:
        with rasterio.open(reference_tif) as src:
            profile = src.profile.copy()
            profile.update({
                "dtype": "float32",
                "count": 1,
                "compress": "lzw"
            })

        if len(data.shape) == 1:
            data_2d = data.reshape((profile["height"], profile["width"])).astype("float32")
        else:
            data_2d = data.astype("float32")

        with rasterio.open(filename, "w", **profile) as dst:
            dst.write(data_2d, 1)
    except Exception as e:
        logger.error(f"Error saving GeoTIFF {filename}: {e}", exc_info=True)

def plot_topography(data, shape, title, output_path, cmap=None, vmin=None, vmax=None,
                    cell_size=None, subtitle=None):
    """Render terrain as shaded relief: an earth-tone elevation colormap blended
    with a sun-angle hillshade, so the output reads like a natural aerial/
    satellite photo of the terrain rather than a flat elevation-colored map.

    cmap defaults to a green-to-brown earth-tone ramp (_EARTH_CMAP); pass a
    named colormap string to override it if a flat (non-shaded) look with a
    different palette is ever wanted instead.
    """
    z = data.reshape(shape).astype(float)
    nodata_mask = ~np.isfinite(z)

    if isinstance(cmap, str):
        cmap = plt.get_cmap(cmap)
    elif cmap is None:
        cmap = _EARTH_CMAP

    valid = z[~nodata_mask]
    if valid.size == 0:
        return  # nothing real to plot (e.g. an all-NoData tile)

    if vmin is None:
        vmin = float(valid.min())
    if vmax is None:
        vmax = float(valid.max())
    if vmax <= vmin:
        vmax = vmin + 1.0  # avoid a degenerate (flat) elevation range

    # Hillshading needs a real (non-NaN) surface for its slope/aspect
    # calculation; fill NoData with the domain's own lowest elevation so it
    # doesn't create a fake cliff at the mask boundary, then paint it back to
    # white afterward so NoData still reads as blank, not as valid terrain.
    z_filled = np.where(nodata_mask, vmin, z)

    ls = LightSource(azdeg=315, altdeg=45)
    rgb = ls.shade(z_filled, cmap=cmap, vmin=vmin, vmax=vmax,
                   blend_mode='soft', vert_exag=2.0)
    rgb[nodata_mask] = 1.0  # white, matching this codebase's NoData convention

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.imshow(rgb)

    # The shaded image is plain RGB(A), not a scalar-mapped image, so the
    # colorbar needs its own ScalarMappable sharing the same cmap/range.
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=Normalize(vmin=vmin, vmax=vmax))
    fig.colorbar(sm, ax=ax, label='Elevation (m)')

    titled(ax, title,
            subtitle or "Height of the ground (colour) — shading shows the hills and valleys")
    apply_map_axes(ax, shape, cell_size)
    plt.tight_layout()
    plt.savefig(output_path)
    plt.close()

def plot_difference(data, shape, title, output_path, vmin=None, vmax=None,
                    scaling="linear", hillshade_elev=None, subtitle=None, cell_size=None,
                    sites=None):
    """Render an erosion/deposition difference map.

    scaling="linear" keeps the original symmetric RdBu scale. scaling="symlog"
    applies a symmetric-log normalization so small-magnitude erosion stays
    visible even when deposition (or vice-versa) dominates the range.

    If hillshade_elev (the corresponding terrain) is supplied, the change is
    drawn semi-transparently over a shaded-relief underlay so it is read in its
    topographic context.
    """
    fig, ax = plt.subplots(figsize=(12, 8))

    auto_scale = vmin is None or vmax is None
    if auto_scale:
        max_abs = symmetric_limit(data)
        vmin = -max_abs
        vmax = max_abs
    else:
        max_abs = max(abs(vmin), abs(vmax))
        auto_scale = is_auto_limit(max_abs, data)

    # Optional shaded-relief underlay.
    draped = hillshade_elev is not None
    if draped:
        draw_hillshade(ax, hillshade_elev, shape)

    overlay_alpha = 0.6 if draped else 1.0

    if scaling == "symlog":
        # linthresh = region near zero treated linearly; below it small changes
        # are amplified. Use a small fraction of the range so faint erosion shows.
        linthresh = max(max_abs / 50.0, 1e-6)
        norm = SymLogNorm(linthresh=linthresh, vmin=-max_abs, vmax=max_abs, base=10)
        im = ax.imshow(data.reshape(shape), cmap='RdBu', norm=norm, alpha=overlay_alpha)
    else:
        im = ax.imshow(data.reshape(shape), cmap='RdBu', vmin=vmin, vmax=vmax,
                       alpha=overlay_alpha)

    # Arrows on both ends: some places changed more than the scale shows.
    cbar = fig.colorbar(im, ax=ax, label='Change in ground height (m)  —  red: lowered, blue: raised',
                        extend='both')
    if scaling == "symlog":
        # Plain metres (0.1, 1, -1) instead of powers of ten.
        from matplotlib.ticker import FuncFormatter
        cbar.formatter = FuncFormatter(lambda v, _: f"{v:g}")
        cbar.update_ticks()

    draw_site_outlines(ax, sites)
    titled(ax, title, subtitle or DIFF_SUBTITLE)
    apply_map_axes(ax, shape, cell_size)

    plt.tight_layout()
    # What the colour scale covers, in plain words, under the map.
    fig.subplots_adjust(bottom=max(fig.subplotpars.bottom, 0.13 if scaling == "symlog" else 0.1))
    fig.text(0.5, 0.015, range_note(max_abs, auto=auto_scale, log=scaling == "symlog"),
             ha="center", va="bottom", fontsize=10, color="0.25", linespacing=1.5)
    plt.savefig(output_path)
    plt.close()

    return max_abs


# Five change classes, most-eroded first. Colours differ in lightness as well
# as hue (dark red -> light red -> grey -> light blue -> dark blue), so the
# classes stay distinguishable for colour-blind readers and in greyscale.
CHANGE_CLASSES = (
    (-2, "Strong erosion", "#b2182b"),
    (-1, "Erosion", "#f4a582"),
    (0, "Stable", "#e0e0e0"),
    (1, "Deposition", "#92c5de"),
    (2, "Strong deposition", "#2166ac"),
)


def _fmt_m(v):
    v = abs(float(v))
    if v >= 10:
        return f"{v:.0f}"
    if v >= 1:
        return f"{v:.1f}"
    return f"{v:.2f}"


def classify_change(data, stable=None, strong_erosion=None, strong_deposition=None,
                    stable_floor=0.05):
    """Sort each cell's elevation change (m) into five classes:
    -2 strong erosion, -1 erosion, 0 stable, +1 deposition, +2 strong deposition
    (NaN stays NaN).

    Thresholds are in metres. Any not given are derived from this run's own
    change so the map works for any landscape size or relief:

    - stable: changes smaller than this count as "basically unchanged" --
      10% of the 99th-percentile absolute change, but never below
      ``stable_floor`` (5 cm). This keeps the thin, near-uniform soil
      stripping on hillslopes from painting the whole map as eroded.
    - strong_erosion / strong_deposition: half of the 99th-percentile
      erosion (resp. deposition) depth, and at least twice ``stable``, so
      "strong" always marks the run's real hotspots.

    Returns (classes, info) where info holds the thresholds used and each
    class's share of the valid area (fractions 0-1).
    """
    arr = np.asarray(data, dtype=float)
    valid = arr[np.isfinite(arr)]

    if stable is None:
        p99 = float(np.percentile(np.abs(valid), 99)) if valid.size else 0.0
        stable = max(stable_floor, 0.1 * p99)
    stable = float(stable)

    def _strong(mags):
        if mags.size == 0:
            return 2.0 * stable
        return max(2.0 * stable, 0.5 * float(np.percentile(mags, 99)))

    if strong_erosion is None:
        strong_erosion = _strong(-valid[valid < -stable])
    if strong_deposition is None:
        strong_deposition = _strong(valid[valid > stable])

    cls = np.zeros_like(arr)
    cls[arr < -stable] = -1
    cls[arr < -strong_erosion] = -2
    cls[arr > stable] = 1
    cls[arr > strong_deposition] = 2
    cls[~np.isfinite(arr)] = np.nan

    n = max(int(np.isfinite(cls).sum()), 1)
    fractions = {int(code): float(np.sum(cls == code)) / n for code, _, _ in CHANGE_CLASSES}
    info = {
        "stable": stable,
        "strong_erosion": float(strong_erosion),
        "strong_deposition": float(strong_deposition),
        "fractions": fractions,
    }
    return cls, info


def change_class_labels(info):
    """Legend text for each class code, with its range in metres and its
    share of the area, e.g. "Strong erosion (lowered > 30 m) - 8% of area"."""
    s, se, sd = info["stable"], info["strong_erosion"], info["strong_deposition"]
    ranges = {
        -2: f"lowered more than {_fmt_m(se)} m",
        -1: f"lowered {_fmt_m(s)}–{_fmt_m(se)} m",
        0: f"changed less than {_fmt_m(s)} m",
        1: f"raised {_fmt_m(s)}–{_fmt_m(sd)} m",
        2: f"raised more than {_fmt_m(sd)} m",
    }
    out = {}
    for code, name, _ in CHANGE_CLASSES:
        pct = 100.0 * info["fractions"].get(code, 0.0)
        pct_txt = f"{pct:.0f}%" if pct >= 1 or pct == 0 else "<1%"
        out[code] = f"{name} ({ranges[code]}) — {pct_txt} of area"
    return out


def plot_erosion_deposition_mask(data, shape, output_path, threshold=None,
                                 uplift_removed=False, hillshade_elev=None,
                                 reference_tif=None, cell_size=None, sites=None,
                                 events=None):
    """Render a five-class change map: strong erosion / erosion / stable /
    deposition / strong deposition (see classify_change for the thresholds).

    `threshold` optionally fixes the "stable" band in metres; by default it
    is derived from the run's own change.

    If hillshade_elev (the corresponding terrain) is supplied, the classes
    are drawn over a shaded-relief underlay; the "stable" class is kept
    nearly transparent so the terrain shows through where nothing happened
    and the eye goes to the classes that changed.

    If reference_tif (the original input DEM, for georeferencing) is
    supplied, the class codes (-2..+2) are also saved as a GeoTIFF alongside
    the PNG (same basename, .tif extension), for use in GIS software.

    `events` (from science_plots.change_events) marks where the ground first
    started to change (circle) and where it changed most (star).

    Returns (output_path, info) with info from classify_change.
    """
    arr = data.reshape(shape).astype(float)
    cls, info = classify_change(arr, stable=threshold)

    if reference_tif is not None:
        tif_path = os.path.splitext(output_path)[0] + ".tif"
        save_geotiff(tif_path, cls, reference_tif)

    fig, ax = plt.subplots(figsize=(13, 8))

    draped = hillshade_elev is not None
    if draped:
        draw_hillshade(ax, hillshade_elev, shape)

    # Build the RGBA image directly so each class can have its own opacity
    # (stable nearly see-through, changed classes strong). Nearest-neighbour
    # display keeps every pixel a real class (no blended in-between colours).
    from matplotlib.colors import to_rgba
    rgba = np.zeros(shape + (4,), dtype=float)
    for code, _, colour in CHANGE_CLASSES:
        sel = cls == code
        r, g, b, _a = to_rgba(colour)
        alpha = (0.15 if code == 0 else 0.8) if draped else 1.0
        rgba[sel] = (r, g, b, alpha)
    ax.imshow(rgba, interpolation="nearest")

    from matplotlib.patches import Patch
    labels = change_class_labels(info)
    legend = [Patch(facecolor=colour, edgecolor="#999999", label=labels[code])
              for code, _, colour in CHANGE_CLASSES]
    classes_legend = ax.legend(handles=legend, loc="upper left", bbox_to_anchor=(1.02, 1.0),
                               framealpha=0.95, fontsize=9.5, title="How much the ground changed",
                               title_fontsize=10)

    if events:
        # Onset and peak: a cyan circle and a gold star, explained in a second
        # legend under the classes (so nothing is written over the map).
        from matplotlib.lines import Line2D
        first, big = events["first"], events["biggest"]

        def what(ev):
            verb = "lowered" if ev["value"] < 0 else "raised"
            return f"{verb} {_fmt_m(abs(ev['value']))} m"

        # Small, but a dark edge round each keeps them easy to spot on any
        # colour without hiding the change around them.
        ax.scatter([first["col"]], [first["row"]], s=70, facecolors="none",
                   edgecolors="#111111", linewidths=3.2, zorder=5)
        ax.scatter([first["col"]], [first["row"]], s=70, facecolors="none",
                   edgecolors="#00e5ff", linewidths=1.6, zorder=5)
        ax.scatter([big["col"]], [big["row"]], s=95, marker="*", facecolors="#ffd400",
                   edgecolors="#111111", linewidths=0.9, zorder=6)
        ax.add_artist(classes_legend)
        ax.legend(handles=[
            Line2D([], [], marker="o", linestyle="", markersize=8, markerfacecolor="none",
                   markeredgecolor="#00e5ff", markeredgewidth=1.8,
                   label=f"First change: by year {first.get('seen_at', first['time']):g} "
                         f"({what(first)} by then)\n"
                         f"at {first['where']}"),
            Line2D([], [], marker="*", linestyle="", markersize=11, markerfacecolor="#ffd400",
                   markeredgecolor="#111111", markeredgewidth=0.9,
                   label=f"Biggest change: {what(big)} (began ≈ {big['time']:.0f} yr)\n"
                         f"at {big['where']}"),
        ], loc="upper left", bbox_to_anchor=(1.02, 0.55), framealpha=0.95, fontsize=9.5,
            title="When and where it started", title_fontsize=10, labelspacing=1.1)

    draw_site_outlines(ax, sites)
    titled(ax, "Erosion / Deposition Map",
            "Where the ground was lowered (red) or raised (blue), grouped by how much"
            + (" — tectonic uplift removed" if uplift_removed else ""))
    apply_map_axes(ax, shape, cell_size)

    plt.tight_layout()
    # bbox_inches="tight" keeps the outside-the-map legends from being clipped
    # (the first one has to be named, or only the last one is measured).
    plt.savefig(output_path, bbox_inches="tight", bbox_extra_artists=[classes_legend])
    plt.close()

    return output_path, info


# Changes smaller than this (m) are left uncoloured on the side-by-side map,
# the same floor classify_change uses for its "stable" band.
SEPARATE_MAP_FLOOR = 0.05


def plot_erosion_and_deposition_separately(data, shape, output_path, hillshade_elev=None,
                                           cell_size=None, uplift_removed=False,
                                           floor=SEPARATE_MAP_FLOOR, sites=None):
    """Erosion and deposition as two maps side by side, each on its own
    colour scale.

    On the combined map both share one scale, set by the largest changes.
    When erosion dominates (as in most upland basins), that scale is so wide
    that real but smaller deposition -- valley floors, fans, a lake filling
    in -- falls into "stable" and disappears. Here each panel's scale comes
    from its own changes only (99th percentile), so both are readable.
    Returns output_path, or None if there is nothing valid to draw.
    """
    try:
        arr = np.asarray(data, dtype=float).reshape(shape)
        valid = np.isfinite(arr)
        if not valid.any():
            return None
        n_valid = int(valid.sum())

        panels = (
            ("Where the ground was lowered", "Reds", np.where(valid & (arr < -floor), -arr, np.nan),
             "Depth lowered (m)"),
            ("Where sediment was laid down", "Blues", np.where(valid & (arr > floor), arr, np.nan),
             "Thickness laid down (m)"),
        )

        fig, axes = plt.subplots(1, 2, figsize=(16, 8))
        for i, (ax, (heading, cmap_name, values, cbar_label)) in enumerate(zip(axes, panels)):
            if hillshade_elev is not None:
                draw_hillshade(ax, hillshade_elev, shape, light=True)
            shown = values[np.isfinite(values)]
            share = 100.0 * shown.size / n_valid
            if shown.size:
                vmax = max(float(np.percentile(shown, 99)), 2 * floor)
                cmap = plt.get_cmap(cmap_name).copy()
                cmap.set_bad(alpha=0.0)
                im = ax.imshow(values, cmap=cmap, norm=Normalize(vmin=0.0, vmax=vmax),
                               interpolation="nearest")
                fig.colorbar(im, ax=ax, label=cbar_label, shrink=0.75, extend="max")
            draw_site_outlines(ax, sites)
            share_txt = f"{share:.0f}%" if share >= 1 or share == 0 else "<1%"
            titled(ax, heading, f"{share_txt} of the area changed by more than {_fmt_m(floor)} m",
                   fontsize=13, sub_fontsize=9.5)
            apply_map_axes(ax, shape, cell_size, scale_bar=(i == 1), north_arrow=(i == 0))

        fig.suptitle("Separate Erosion and Deposition Maps"
                     + (" (tectonic uplift removed)" if uplift_removed else ""),
                     fontsize=14, fontweight="bold")
        plt.tight_layout()
        plt.savefig(output_path, bbox_inches="tight")
        plt.close()
        return output_path
    except Exception as e:
        logger.error(f"Separate erosion/deposition map failed: {e}", exc_info=True)
        return None
