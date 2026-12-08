"""Real-world map furniture for the static (matplotlib) map plots.

Every map in the app is drawn with ``imshow`` in raster-pixel coordinates
(column, row). That is convenient for drawing but meaningless to a reader, so
``apply_map_axes`` relabels the axes as distances in metres or kilometres from
the map's south-west corner and adds a scale bar and a north arrow.

Raster row 0 is the northern edge (GeoTIFF convention, kept by RasterModel),
so "distance north" counts up from the *bottom* row.

When the cell size is unknown (e.g. a geographic-CRS GeoTIFF whose pixel size
is in degrees, not metres) the plain column/row labels are kept, so a map is
never mislabelled with a wrong distance.
"""

import math

import numpy as np
from matplotlib.colors import LightSource
from matplotlib.ticker import FixedLocator, FixedFormatter, NullLocator

from app.core.logging.manager import LogManager

logger = LogManager.get_logger("engine")

_NICE = (1.0, 2.0, 2.5, 5.0)


def _nice_step(span, target_ticks=5):
    """A round tick step (1/2/2.5/5 x 10^k) giving roughly target_ticks ticks."""
    if span <= 0:
        return 1.0
    raw = span / max(target_ticks, 1)
    mag = 10 ** math.floor(math.log10(raw))
    for n in _NICE:
        if n * mag >= raw:
            return n * mag
    return 10 * mag


def _nice_length(max_len):
    """Largest round length (1/2/2.5/5 x 10^k) not exceeding max_len."""
    if max_len <= 0:
        return 0.0
    mag = 10 ** math.floor(math.log10(max_len))
    best = mag
    for n in _NICE:
        if n * mag <= max_len:
            best = n * mag
    return best


def _fmt(value_m, use_km):
    v = value_m / 1000.0 if use_km else value_m
    if abs(v - round(v)) < 1e-9:
        return f"{int(round(v))}"
    return f"{v:.1f}".rstrip("0").rstrip(".")


def hillshade(elevation, shape=None):
    """Grayscale shaded relief (0-1) of `elevation`, the one sun angle used by
    every map in the app (light from the north-west, 45 degrees up, 2x
    vertical exaggeration). NoData (NaN) is filled with the lowest real
    elevation so the mask edge doesn't read as a cliff."""
    z = np.asarray(elevation, dtype=float)
    if shape is not None:
        z = z.reshape(shape)
    fill = np.nanmin(z) if np.isfinite(z).any() else 0.0
    return LightSource(azdeg=315, altdeg=45).hillshade(np.nan_to_num(z, nan=fill), vert_exag=2.0)


def draw_hillshade(ax, elevation, shape=None, light=False):
    """Draw the hillshade of `elevation` on `ax` as a gray underlay; the
    caller draws its data semi-transparently on top. `light=True` fades it
    to pale grays (no dark shadows), for maps whose data is thin lines or
    small patches that would otherwise get lost in the shading."""
    hs = hillshade(elevation, shape)
    if light:
        ax.imshow(0.74 + 0.26 * hs, cmap="gray", vmin=0.0, vmax=1.0)
    else:
        ax.imshow(hs, cmap="gray")


def cell_size_from_tif(path):
    """(dx, dy) in metres from a GeoTIFF, or None if its CRS isn't projected
    in metres (geographic degrees, unknown CRS, or no file)."""
    import os
    import rasterio
    from rasterio.errors import RasterioError
    if not path or not os.path.exists(path):
        return None
    try:
        with rasterio.open(path) as src:
            crs = src.crs
            if crs is None or not crs.is_projected:
                return None
            units = (crs.linear_units or "").lower()
            if units not in ("metre", "meter", "m", "metres", "meters"):
                return None
            dx, dy = src.res
            return float(abs(dx)), float(abs(dy))
    except (OSError, RasterioError, ValueError) as e:
        logger.warning(f"Could not read the cell size of {path}: {e}")
        return None


def _as_dxdy(cell_size):
    if cell_size is None:
        return None
    if isinstance(cell_size, (tuple, list)):
        dx, dy = float(cell_size[0]), float(cell_size[1])
    else:
        dx = dy = float(cell_size)
    if not (dx > 0 and dy > 0 and math.isfinite(dx) and math.isfinite(dy)):
        return None
    return dx, dy


def axis_ticks(n_cells, cell_m, reverse=False, use_km=None):
    """Tick positions (pixel coords) and labels for one map axis.

    reverse=True is for the row axis: distance is measured from the last row
    (the southern edge) upward.
    Returns (positions, labels, use_km).
    """
    extent = n_cells * cell_m
    if use_km is None:
        use_km = extent >= 2000.0
    step = _nice_step(extent)
    positions, labels = [], []
    d = 0.0
    while d <= extent + 1e-6:
        px = d / cell_m - 0.5
        if reverse:
            px = n_cells - 0.5 - d / cell_m
        positions.append(px)
        labels.append(_fmt(d, use_km))
        d += step
    return positions, labels, use_km


def apply_map_axes(ax, shape, cell_size, scale_bar=True, north_arrow=True):
    """Relabel a pixel-coordinate map axes in real-world distances and add a
    scale bar + north arrow. Falls back to column/row labels when the cell
    size is unknown."""
    dxdy = _as_dxdy(cell_size)
    nrows, ncols = int(shape[0]), int(shape[1])

    if dxdy is None:
        ax.set_xlabel("Easting (grid columns)", fontsize=11)
        ax.set_ylabel("Northing (grid rows)", fontsize=11)
        return

    dx, dy = dxdy
    use_km = max(ncols * dx, nrows * dy) >= 2000.0
    unit = "km" if use_km else "m"

    xpos, xlab, _ = axis_ticks(ncols, dx, use_km=use_km)
    ypos, ylab, _ = axis_ticks(nrows, dy, reverse=True, use_km=use_km)
    ax.xaxis.set_major_locator(FixedLocator(xpos))
    ax.xaxis.set_major_formatter(FixedFormatter(xlab))
    ax.yaxis.set_major_locator(FixedLocator(ypos))
    ax.yaxis.set_major_formatter(FixedFormatter(ylab))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_minor_locator(NullLocator())
    ax.set_xlim(-0.5, ncols - 0.5)
    ax.set_ylim(nrows - 0.5, -0.5)
    ax.set_xlabel(f"Distance east ({unit})", fontsize=11)
    ax.set_ylabel(f"Distance north ({unit})", fontsize=11)

    if scale_bar:
        try:
            from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar
            length_m = _nice_length(0.25 * ncols * dx)
            if length_m > 0:
                bar = AnchoredSizeBar(
                    ax.transData, length_m / dx, f"{_fmt(length_m, use_km)} {unit}",
                    loc="lower right", pad=0.5, borderpad=0.6, sep=4,
                    frameon=True, size_vertical=max(nrows * 0.008, 0.5),
                    color="black",
                )
                bar.patch.set_alpha(0.8)
                bar.patch.set_edgecolor("0.6")
                ax.add_artist(bar)
        except Exception as e:  # cosmetic only; the map is still usable
            logger.warning(f"Scale bar skipped: {e}")

    if north_arrow:
        ax.annotate(
            "N", xy=(0.05, 0.95), xytext=(0.05, 0.83), xycoords="axes fraction",
            ha="center", va="center", fontsize=12, fontweight="bold",
            arrowprops=dict(facecolor="black", edgecolor="white", width=4,
                            headwidth=11, headlength=9),
            bbox=dict(boxstyle="circle,pad=0.2", fc="white", ec="0.6", alpha=0.85),
        )
