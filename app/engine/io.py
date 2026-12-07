import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import SymLogNorm, ListedColormap, BoundaryNorm, LightSource, LinearSegmentedColormap, Normalize
import numpy as np

from app.engine.map_axes import apply_map_axes

# Plain-language captions shared by the run's own plots and the 2D tab's
# interactive regeneration (visualization.regenerate_2d_difference_map), so a
# rescaled map never shows different wording than the original.
DIFF_SUBTITLE = ("How much the ground changed over the run: red = lowered (eroded), "
                 "blue = raised (sediment deposited)")
DIFF_SUBTITLE_WITH_UPLIFT = ("How much the ground changed over the run, including tectonic uplift: "
                             "red = lowered, blue = raised")
GEOMORPHIC_SUBTITLE = ("Erosion and deposition only (tectonic uplift removed): "
                       "red = lowered, blue = raised")


# Earth-tone elevation colormap (green lowland -> olive -> brown -> pale tan
# highland), used with hillshading in plot_topography so terrain reads like a
# natural aerial/satellite photo instead of matplotlib's default flat 'terrain'
# colormap (which tints low elevations blue, implying water on dry land).
_EARTH_CMAP = LinearSegmentedColormap.from_list(
    "earth_terrain",
    ["#1a4314", "#4a7c2c", "#a0a028", "#8b5a2b", "#d9c9a3"],
)


def _titled(ax, main, sub=None):
    """Bold title plus a small italic caption saying what the map shows."""
    ax.set_title(main, fontsize=14, fontweight="bold", pad=(22 if sub else 12))
    if sub:
        ax.text(0.5, 1.0, sub, transform=ax.transAxes, ha="center", va="bottom",
                fontsize=9.5, color="0.40", style="italic")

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
        print(f"Error saving GeoTIFF {filename}: {e}")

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

    _titled(ax, title,
            subtitle or "Height of the ground (colour) — shading shows the hills and valleys")
    apply_map_axes(ax, shape, cell_size)
    plt.tight_layout()
    plt.savefig(output_path)
    plt.close()

def plot_difference(data, shape, title, output_path, vmin=None, vmax=None,
                    scaling="linear", hillshade_elev=None, subtitle=None, cell_size=None):
    """Render an erosion/deposition difference map.

    scaling="linear" keeps the original symmetric RdBu scale. scaling="symlog"
    applies a symmetric-log normalization so small-magnitude erosion stays
    visible even when deposition (or vice-versa) dominates the range.

    If hillshade_elev (the corresponding terrain) is supplied, the change is
    drawn semi-transparently over a shaded-relief underlay so it is read in its
    topographic context.
    """
    fig, ax = plt.subplots(figsize=(12, 8))

    if vmin is None or vmax is None:
        valid_data = data[~np.isnan(data)]
        if valid_data.size > 0:
            max_abs = float(np.nanpercentile(np.abs(valid_data), 99))
            if max_abs == 0:
                max_abs = 0.1
        else:
            max_abs = 1.0
        vmin = -max_abs
        vmax = max_abs
    else:
        max_abs = max(abs(vmin), abs(vmax))

    # Optional shaded-relief underlay.
    draped = hillshade_elev is not None
    if draped:
        z = np.asarray(hillshade_elev, dtype=float).reshape(shape)
        ls = LightSource(azdeg=315, altdeg=45)
        hs = ls.hillshade(np.nan_to_num(z, nan=np.nanmin(z)), vert_exag=2.0)
        ax.imshow(hs, cmap="gray")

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

    fig.colorbar(im, ax=ax, label='Change in ground height (m)  —  red: lowered, blue: raised')

    _titled(ax, title, subtitle or DIFF_SUBTITLE)
    apply_map_axes(ax, shape, cell_size)

    plt.tight_layout()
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
                                 reference_tif=None, cell_size=None):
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

    Returns (output_path, info) with info from classify_change.
    """
    arr = data.reshape(shape).astype(float)
    cls, info = classify_change(arr, stable=threshold)

    if reference_tif is not None:
        import os
        tif_path = os.path.splitext(output_path)[0] + ".tif"
        save_geotiff(tif_path, cls, reference_tif)

    fig, ax = plt.subplots(figsize=(13, 8))

    draped = hillshade_elev is not None
    if draped:
        z = np.asarray(hillshade_elev, dtype=float).reshape(shape)
        ls = LightSource(azdeg=315, altdeg=45)
        hs = ls.hillshade(np.nan_to_num(z, nan=np.nanmin(z)), vert_exag=2.0)
        ax.imshow(hs, cmap="gray")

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
    ax.legend(handles=legend, loc="upper left", bbox_to_anchor=(1.02, 1.0),
              framealpha=0.95, fontsize=9.5, title="How much the ground changed",
              title_fontsize=10)

    _titled(ax, "Erosion / Deposition Map",
            "Where the ground was lowered (red) or raised (blue), grouped by how much"
            + (" — tectonic uplift removed" if uplift_removed else ""))
    apply_map_axes(ax, shape, cell_size)

    plt.tight_layout()
    # bbox_inches="tight" keeps the outside-the-map legend from being clipped.
    plt.savefig(output_path, bbox_inches="tight")
    plt.close()

    return output_path, info
