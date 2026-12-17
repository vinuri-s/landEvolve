import plotly.graph_objects as go
import rasterio
import numpy as np
import os

from app.core.constants import SimulationDefaults
from app.core.logging.manager import LogManager
from app.engine.io import is_auto_limit, load_site_outlines, range_note, symmetric_limit

logger = LogManager.get_logger("engine")


# Earth-tone elevation colorscale (green lowland -> olive -> brown -> pale tan
# highland), the same palette as the 2D shaded-relief terrain plots
# (app/engine/io.py's _EARTH_CMAP), so the 3D view matches the 2D maps
# instead of Plotly's built-in 'Earth' scale (which tints low elevations
# blue, implying water on dry land).
_EARTH_COLORSCALE = [
    [0.0, "#1a4314"],
    [0.25, "#4a7c2c"],
    [0.5, "#a0a028"],
    [0.75, "#8b5a2b"],
    [1.0, "#d9c9a3"],
]

# Realistic terrain lighting for go.Surface: a raking light (low-angle,
# off to one side) reveals slope/relief the way sun-angle hillshading does
# on the 2D maps, computed live by WebGL as the surface is lit -- so it
# stays correct as the user rotates the camera, not baked into a texture.
# High diffuse + low specular/fresnel because terrain is matte, not glossy;
# moderate ambient so shadowed slopes aren't pure black.
_TERRAIN_LIGHTING = dict(ambient=0.55, diffuse=0.85, specular=0.15,
                         roughness=0.9, fresnel=0.05)
_TERRAIN_LIGHTPOSITION = dict(x=-100, y=-150, z=80)

# Plotly's generated HTML has an unstyled <body> (no height set). A plot div
# with height:100% resolves against that undefined parent height as if it
# were "auto" (per the CSS percentage-height rule), so Plotly falls back to
# some default intrinsic size instead of actually filling the browser
# window -- this silently undersizes every plot exported via write_html
# this way, not just one specific figure. Setting html/body to genuinely
# fill the viewport, then forcing one resize once that's in place, is the
# real fix; every generated-HTML script in this module should run this
# first.
_FIX_HTML_BODY_FILL_SCRIPT = """
    document.documentElement.style.height = '100%';
    document.body.style.height = '100%';
    document.body.style.margin = '0';
    if (gd && window.Plotly) { Plotly.Plots.resize(gd); }
"""

# Plotly sizes a 3D scene to fit the *shorter* dimension of its container
# (constrained by aspectratio/aspectmode), so a fixed camera distance that
# looks right on one window size leaves the surface small with wide empty
# margins on a much wider or narrower one -- there is no single fixed value
# that "fills the space" on every screen. This script runs client-side after
# the plot loads (and again on every resize) to recompute the camera eye
# distance from the container's *actual* current aspect ratio, so the
# surface fills the available space on whatever screen/window it's actually
# viewed on, not just the size it happened to be generated at.
#
# Direction is fixed (the viewing angle that framed the terrain well without
# hiding the z-axis behind it, tuned separately from distance); only the
# distance (vector magnitude) is recomputed per aspect ratio. Wider
# containers are more height-constrained relative to the surface's own
# aspect ratio, so they need a *closer* camera to fill the extra width;
# narrower/taller containers need to back off to avoid clipping. The
# magnitude formula and its clamp bounds were tuned empirically against
# several real aspect ratios (roughly square through ~2:1 wide).
_CAMERA_FIT_SCRIPT = """
(function() {
    var gd = document.getElementsByClassName('plotly-graph-div')[0];
    if (!gd) return;
""" + _FIX_HTML_BODY_FILL_SCRIPT + """
    var ux = 0.870, uy = 0.328, uz = 0.369;  // unit eye direction
    function fitCamera() {
        Plotly.Plots.resize(gd);
        var w = gd.clientWidth, h = gd.clientHeight;
        if (!w || !h) return;
        var ratio = w / h;
        var mag = 1.55 - 0.5 * (ratio - 1);
        mag = Math.max(0.85, Math.min(1.6, mag));
        // Terrain drawn at true height can be taller than the old fixed box
        // (height 0.5); step back in proportion so it isn't cut off.
        var ar = (gd.layout.scene && gd.layout.scene.aspectratio) || {};
        mag *= Math.max(1, 2 * (ar.z || 0.5));
        Plotly.relayout(gd, {
            'scene.camera.eye': {x: ux * mag, y: uy * mag, z: uz * mag}
        });
    }
    fitCamera();
    var resizeTimer;
    window.addEventListener('resize', function() {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(fitCamera, 150);
    });
})();
"""

# For 2D Plotly figures (no camera to fit) that just need the html/body-fill
# bug above fixed, plus a proper resize on every window resize (not only on
# load) since config={"responsive": True} alone was not reliably catching
# it in testing.
_RESPONSIVE_FILL_SCRIPT = """
(function() {
    var gd = document.getElementsByClassName('plotly-graph-div')[0];
    if (!gd) return;
""" + _FIX_HTML_BODY_FILL_SCRIPT + """
    var resizeTimer;
    window.addEventListener('resize', function() {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(function() { Plotly.Plots.resize(gd); }, 150);
    });
})();
"""


# -----------------------------
# SPACE regime diagnostic tool
# -----------------------------
def diagnose_space_regime(z_diff):

    pos = int(np.sum(z_diff > 0))
    neg = int(np.sum(z_diff < 0))

    max_pos = float(np.nanmax(z_diff)) if np.any(z_diff > 0) else 0.0
    min_neg = float(np.nanmin(z_diff)) if np.any(z_diff < 0) else 0.0
    abs_max = float(np.nanmax(np.abs(z_diff)))

    net = float(np.nansum(z_diff))

    regime_label = ""
    if pos < 0.01 * max(neg, 1):
        regime_label = "⚠️ Transport-dominated system → Deposition suppressed or highly transient"
    if net < 0:
        label = "→ Net sediment export dominates domain"
        regime_label = (regime_label + "\n" + label).strip() if regime_label else label

    logger.info("--- SPACE REGIME DIAGNOSTIC ---")
    logger.info(f"Deposition cells: {pos}")
    logger.info(f"Erosion cells: {neg}")
    logger.info(f"Max deposition: {max_pos:.4f} m")
    logger.info(f"Max erosion: {min_neg:.4f} m")
    logger.info(f"Absolute max elevation change: {abs_max:.4f} m")
    logger.info(f"Net sediment change: {net:.4f}")
    for line in regime_label.splitlines():
        logger.info(line)
    logger.info("--------------------------------")

    return {
        "abs_max_change": abs_max,
        "deposition_cells": pos,
        "erosion_cells": neg,
        "max_deposition": max_pos,
        "max_erosion": min_neg,
        "net_change": net,
        "regime_label": regime_label,
    }


# -----------------------------
# Read + downsample GeoTIFF
# -----------------------------
# Height stretch for the 3D view. Heights are shown at true scale unless the
# area is flat for its size (relief under a tenth of its longest side, as in
# a large basin or low terraces); then they are lifted just enough to read
# the shape, never more than MAX_AUTO_STRETCH, in half steps.
STRETCH_TARGET_RELIEF_SHARE = 0.10
# Label of the timeline's one sites button: what a click will do.
SITES_BTN_HIDE = "Hide sites"
SITES_BTN_SHOW = "Show sites"
MAX_AUTO_STRETCH = 3.0


def auto_height_stretch(width_m, height_m, relief_m):
    """The automatic height stretch for an area width_m x height_m with
    relief_m of relief: 1 (true scale) up to MAX_AUTO_STRETCH."""
    longest = max(float(width_m), float(height_m))
    if longest <= 0 or not relief_m or relief_m <= 0:
        return 1.0
    wanted = STRETCH_TARGET_RELIEF_SHARE * longest / float(relief_m)
    return float(min(MAX_AUTO_STRETCH, max(1.0, round(wanted * 2) / 2)))


def height_stretch_note(stretch, automatic):
    """One plain line for the 3D caption saying how heights are shown."""
    if stretch == 1:
        text = "Heights shown at true scale"
    else:
        text = f"Heights stretched {stretch:g}× so the slopes are easier to see"
    # The automatic stretch needs no tag; a value passed in by code says so.
    return text + ("" if automatic else " (chosen setting)")


def _distance_axes(n_rows, n_cols, cell_x, cell_y):
    """Plotly axis settings that label a pixel-indexed heatmap/surface in
    metres or km from the south-west corner (row 0 = north edge). Returns
    (xaxis, yaxis) dicts to merge into the layout, or (None, None) when the
    cell size is unknown so the caller keeps its grid-column/row labels."""
    if not cell_x or not cell_y or cell_x <= 0 or cell_y <= 0:
        return None, None
    from app.engine.map_axes import axis_ticks
    use_km = max(n_cols * cell_x, n_rows * cell_y) >= 2000.0
    unit = "km" if use_km else "m"
    xv, xt, _ = axis_ticks(n_cols, cell_x, use_km=use_km)
    yv, yt, _ = axis_ticks(n_rows, cell_y, reverse=True, use_km=use_km)
    return (dict(tickmode="array", tickvals=xv, ticktext=xt, title=f"Distance east ({unit})"),
            dict(tickmode="array", tickvals=yv, ticktext=yt, title=f"Distance north ({unit})"))


def _downsample_steps(shape, max_dim):
    """Row/column strides used when a grid is thinned to max_dim for HTML."""
    if shape[0] > max_dim or shape[1] > max_dim:
        return max(1, shape[0] // max_dim), max(1, shape[1] // max_dim)
    return 1, 1


def read_and_downsample(path, max_dim=400):

    if not os.path.exists(path):
        return None

    with rasterio.open(path) as src:
        data = src.read(1)

        if src.nodata is not None:
            data = data.astype(float)
            data[data == src.nodata] = np.nan

        step_r, step_c = _downsample_steps(data.shape, max_dim)
        data = data[::step_r, ::step_c]

    return data


def _site_traces_3d(sites, z, full_shape):
    """The run's sites as lines lying on the 3D terrain `z` (a grid thinned
    from full_shape), with their numbers just above. One "Sites" legend
    entry shows or hides them all."""
    sr, sc = max(1, round(full_shape[0] / z.shape[0])), max(1, round(full_shape[1] / z.shape[1]))
    relief = float(np.nanmax(z) - np.nanmin(z)) if np.isfinite(z).any() else 0.0
    lift = 0.004 * relief                     # just above the ground, so it isn't hidden in it

    def ground(xs, ys):
        cols = np.clip(np.rint(xs).astype(int), 0, z.shape[1] - 1)
        rows = np.clip(np.rint(ys).astype(int), 0, z.shape[0] - 1)
        return z[rows, cols] + lift

    traces, first = [], True
    for site in sites or []:
        label = f"{site['n']}. {site['name']}"
        corner = None
        for xs, ys in site.get("rings") or []:
            # Points along each edge (about one per cell) so the line follows
            # the ground instead of cutting straight through hills.
            px, py = [], []
            for x0, y0, x1, y1 in zip(xs[:-1], ys[:-1], xs[1:], ys[1:]):
                n = max(2, int(np.hypot((x1 - x0) / sc, (y1 - y0) / sr)) + 1)
                px += list(np.linspace(x0, x1, n) / sc)
                py += list(np.linspace(y0, y1, n) / sr)
            if not px:
                continue
            px, py = np.array(px), np.array(py)
            traces.append(go.Scatter3d(
                x=px, y=py, z=ground(px, py), mode="lines",
                line=dict(color="#111111", width=5), name="Sites", legendgroup="sites",
                showlegend=first, hoverinfo="text", text=label))
            first = False
            corner = (px.max(), py.min()) if corner is None else (max(corner[0], px.max()),
                                                                   min(corner[1], py.min()))
        if corner is not None:
            cx, cy = np.array([corner[0]]), np.array([corner[1]])
            traces.append(go.Scatter3d(
                x=cx, y=cy, z=ground(cx, cy) + 6 * lift, mode="text",
                text=[f"<b>{site['n']}</b>"], textfont=dict(color="#111111", size=14),
                legendgroup="sites", showlegend=False, hoverinfo="text", hovertext=[label]))
    return traces


# -----------------------------
# 3D comparison generator
# -----------------------------
def generate_3d_comparison_html(
    input_tiff,
    output_tiff,
    output_html_path,
    vmin=None,
    vmax=None,
    force_diff_mode=False,
    remove_uplift=False,
    height_stretch=None,
):
    """The interactive 3D before/after view. `height_stretch` multiplies
    heights against the ground distances: None picks it automatically
    (auto_height_stretch), 1 is true scale. The ground keeps its real
    proportions."""

    try:
        z_input = read_and_downsample(input_tiff)
        z_final = read_and_downsample(output_tiff)

        if z_input is None or z_final is None:
            logger.error("3D view: could not read the input or output GeoTIFF.")
            return False

        if z_input.shape != z_final.shape:
            logger.warning("3D view: input and output shapes differ; trimming to the overlap.")
            min_x = min(z_input.shape[0], z_final.shape[0])
            min_y = min(z_input.shape[1], z_final.shape[1])
            z_input = z_input[:min_x, :min_y]
            z_final = z_final[:min_x, :min_y]

        # -----------------------------
        # Difference
        # -----------------------------
        z_diff = z_final - z_input

        # Optionally subtract tectonic uplift (sibling uplift.tif) so the
        # difference surface shows the geomorphic erosion/deposition signal
        # instead of being dominated by uniform uplift.
        uplift_subtracted = False
        if remove_uplift:
            uplift_tiff = os.path.join(os.path.dirname(output_tiff), "uplift.tif")
            if os.path.exists(uplift_tiff):
                z_uplift = read_and_downsample(uplift_tiff)
                if z_uplift is not None and z_uplift.shape == z_diff.shape:
                    z_diff = z_diff - z_uplift
                    uplift_subtracted = True

        diagnose_space_regime(z_diff)

        # Shared elevation range (union of input and final) so the z-axis and
        # the Input/Output color scales are both pinned to the same true
        # range, instead of Plotly auto-scaling each trace's color to its own
        # min/max independently.
        z_lo = float(np.nanmin([np.nanmin(z_input), np.nanmin(z_final)]))
        z_hi = float(np.nanmax([np.nanmax(z_input), np.nanmax(z_final)]))
        if not (np.isfinite(z_lo) and np.isfinite(z_hi)) or z_lo == z_hi:
            z_axis_range = None
        else:
            z_axis_range = [z_lo, z_hi]

        # -----------------------------
        # Robust scaling
        # -----------------------------
        scale = symmetric_limit(z_diff)

        if vmin is not None and vmax is not None:
            cmin = vmin
            cmax = vmax
        else:
            cmin = -scale
            cmax = scale

        is_diff_mode = (vmin is not None or vmax is not None) or force_diff_mode

        # -----------------------------
        # Traces
        # -----------------------------
        trace_final = go.Surface(
            z=z_final,
            colorscale=_EARTH_COLORSCALE,
            cmin=z_lo, cmax=z_hi,
            name='Output Elevation',
            visible=not is_diff_mode,
            colorbar=dict(title='Elevation (m)'),
            lighting=_TERRAIN_LIGHTING,
            lightposition=_TERRAIN_LIGHTPOSITION,
        )

        trace_input = go.Surface(
            z=z_input,
            colorscale=_EARTH_COLORSCALE,
            cmin=z_lo, cmax=z_hi,
            name='Input Elevation',
            visible=False,
            colorbar=dict(title='Elevation (m)'),
            lighting=_TERRAIN_LIGHTING,
            lightposition=_TERRAIN_LIGHTPOSITION,
        )

        # FIXED COLOR SCALE HERE
        trace_diff = go.Surface(
            z=z_final,
            surfacecolor=z_diff,
            colorscale='RdBu',   # ✅ erosion = red, deposition = blue
            cmin=cmin,
            cmax=cmax,
            name='Erosion/Deposition',
            visible=is_diff_mode,
            colorbar=dict(title='Change (m)'),
            # Same relief lighting on the geometry so terrain shape stays
            # legible in the diff view too; the RdBu colorscale still drives
            # the actual erosion/deposition color, lighting only shades it.
            lighting=_TERRAIN_LIGHTING,
            lightposition=_TERRAIN_LIGHTPOSITION,
        )

        # -----------------------------
        # Layout
        # -----------------------------
        fig = go.Figure(data=[trace_final, trace_input, trace_diff])

        # The user's sites (if the run had any), on every view.
        site_traces = []
        sites = load_site_outlines(os.path.dirname(output_tiff))
        if sites:
            try:
                with rasterio.open(output_tiff) as _src:
                    full_shape = (_src.height, _src.width)
                site_traces = _site_traces_3d(sites, z_final, full_shape)
            except (OSError, rasterio.errors.RasterioError, ValueError) as e:
                logger.warning(f"3D view: drawing without the sites ({e}).")
        # Only on the Difference Map, where the change around them shows.
        for t in site_traces:
            t.visible = is_diff_mode
            fig.add_trace(t)
        n_sites = len(site_traces)

        # Real-world distance axes (m / km) when the GeoTIFF is in metres;
        # read_and_downsample may have thinned the grid, so scale the cell
        # size by the same stride.
        from app.engine.map_axes import cell_size_from_tif
        _x3d = dict(title='Easting (grid columns)')
        _y3d = dict(title='Northing (grid rows)', autorange='reversed')
        _cs = cell_size_from_tif(output_tiff)
        # Real proportions: the longer side is 1, the other and the height
        # in the same units (heights times the stretch). Without a cell size
        # in metres, fall back to the old fixed box.
        aspect = dict(x=1, y=1, z=0.5)
        stretch_used, stretch_auto = None, height_stretch is None
        if _cs and z_axis_range:
            try:
                with rasterio.open(output_tiff) as _src:
                    _w_m, _h_m = _src.width * float(_cs[0]), _src.height * float(_cs[1])
                _relief = z_axis_range[1] - z_axis_range[0]
                stretch_used = (auto_height_stretch(_w_m, _h_m, _relief) if stretch_auto
                                else float(height_stretch))
                _long = max(_w_m, _h_m)
                aspect = dict(x=_w_m / _long, y=_h_m / _long,
                              z=_relief * stretch_used / _long)
            except (OSError, rasterio.errors.RasterioError, ValueError, ZeroDivisionError) as e:
                logger.warning(f"3D view: keeping the fixed box shape ({e}).")
                stretch_used = None
        if _cs:
            try:
                with rasterio.open(output_tiff) as _src:
                    _full = (_src.height, _src.width)
                _sr = max(1, round(_full[0] / z_final.shape[0]))
                _sc = max(1, round(_full[1] / z_final.shape[1]))
                _xa, _ya = _distance_axes(z_final.shape[0], z_final.shape[1],
                                          _cs[0] * _sc, _cs[1] * _sr)
                if _xa:
                    _x3d = _xa
                    _y3d = dict(_ya, autorange='reversed')
            except (OSError, rasterio.errors.RasterioError, ValueError, ZeroDivisionError) as e:
                logger.warning(f"3D view: keeping grid column/row axes ({e}).")

        # Pin the shared z-axis to the true elevation range (union of input and
        # final, computed above) so the 3D scale matches the 2D maps exactly,
        # instead of relying on Plotly's ~5% auto-padding which makes the max
        # look inflated.
        z_range = z_axis_range

        # One-line caption per mode, so the viewer always knows what the surface
        # is showing (and that tectonic uplift was removed from the difference).
        _diff_caption = ("Final terrain coloured by change: red = ground lowered (eroded), "
                         "blue = ground raised (deposited)"
                         + (" — tectonic uplift removed" if uplift_subtracted else "")
                         + "<br>" + range_note(max(abs(cmin), abs(cmax)),
                                               auto=(vmin is None or vmax is None
                                                     or is_auto_limit(max(abs(cmin), abs(cmax)), z_diff))))
        _caps = {
            "out":  "Terrain at the end of the run — colour shows ground height (m)",
            "in":   "Terrain at the start of the run — colour shows ground height (m)",
            "diff": _diff_caption,
        }
        if stretch_used is not None:
            _note = height_stretch_note(stretch_used, stretch_auto)
            _caps = {k: v + "<br>" + _note for k, v in _caps.items()}
        def _title_html(cap):
            return ("<b>3D Terrain</b><br>"
                    "<span style='font-size:13px;color:gray'>" + cap + "</span>")

        fig.update_layout(
            # Only the sites have a legend entry: click it to hide them.
            showlegend=bool(site_traces) and is_diff_mode,
            legend=dict(x=0.99, xanchor="right", y=0.99, bgcolor="rgba(255,255,255,0.8)",
                        title=dict(text="Click to show/hide")),
            title=dict(text=_title_html(_caps["diff"] if is_diff_mode else _caps["out"]),
                       x=0.5, xanchor="center", y=0.97, yanchor="top"),
            autosize=True,
            # Trim margins and let the scene fill the whole container so the
            # surface isn't squeezed into the right side with empty space.
            margin=dict(l=0, r=0, b=0, t=64),
            scene=dict(
                domain=dict(x=[0, 1], y=[0, 1]),
                xaxis=_x3d,
                # Row 0 of the raster is north; Plotly maps rows to y increasing
                # upward, so reverse it to keep north at the top like the 2D maps.
                yaxis=_y3d,
                zaxis_title='Ground height (m)',
                zaxis=dict(range=z_range) if z_range else dict(),
                # aspectmode must be 'manual' for the given aspectratio to
                # actually take effect -- without it Plotly silently falls
                # back to 'auto' and computes its own (looser) framing.
                aspectmode='manual',
                aspectratio=aspect,
                # Initial/fallback camera; _CAMERA_FIT_SCRIPT below overrides
                # this immediately on load (and again on resize) based on
                # the *actual* container size, so this value only matters
                # for the brief instant before that script runs.
                camera=dict(eye=dict(x=0.85, y=0.32, z=0.36), center=dict(x=0, y=0, z=-0.05)),
            ),
            updatemenus=[
                dict(
                    type="buttons",
                    direction="left",
                    buttons=[
                        dict(args=[{"visible": [False, True, False] + [False] * n_sites},
                                   {"title.text": _title_html(_caps["in"]), "showlegend": False}],
                             label="Input Elevation",
                             method="update"),

                        dict(args=[{"visible": [True, False, False] + [False] * n_sites},
                                   {"title.text": _title_html(_caps["out"]), "showlegend": False}],
                             label="Output Elevation",
                             method="update"),

                        dict(args=[{"visible": [False, False, True] + [True] * n_sites},
                                   {"title.text": _title_html(_caps["diff"]),
                                    "showlegend": bool(n_sites)}],
                             label="Difference Map",
                             method="update")
                    ],
                    x=0.05,
                    y=1.12
                )
            ]
        )

        fig.write_html(
            output_html_path,
            full_html=True,
            config={"responsive": True},
            default_width="100%",
            default_height="100%",
            post_script=_CAMERA_FIT_SCRIPT,
        )
        return scale

    except Exception as e:
        logger.error(f"3D view generation failed: {e}", exc_info=True)
        return False


# -----------------------------
# Sediment-flow timeline animation (Plotly slider)
# -----------------------------
def _timeline_axes(full_shape, shown_shape, max_dim, cell_size):
    """Axis dicts (title + distance ticks) for a timeline heatmap that may have
    been thinned from full_shape to shown_shape."""
    if cell_size:
        dx, dy = (cell_size if isinstance(cell_size, (tuple, list)) else (cell_size, cell_size))
        sr, sc = _downsample_steps(full_shape, max_dim)
        xa, ya = _distance_axes(shown_shape[0], shown_shape[1], float(dx) * sc, float(dy) * sr)
        if xa:
            return xa, ya
    return dict(title="Easting (grid columns)"), dict(title="Northing (grid rows)")


def _hillshade_data_uri(elevation, shape, target_shape):
    """Render a grayscale hillshade of `elevation` (reshaped to `shape`, then
    downsampled/cropped to `target_shape` to line up pixel-for-pixel with the
    heatmap frames it will sit behind) and return it as a base64 PNG data URI
    for use as a Plotly background image layer."""
    import io
    import base64
    import matplotlib.pyplot as plt
    from app.engine.map_axes import hillshade

    z = np.asarray(elevation, dtype=float).reshape(shape)
    sx = max(1, shape[0] // target_shape[0])
    sy = max(1, shape[1] // target_shape[1])
    z = z[::sx, ::sy][:target_shape[0], :target_shape[1]]

    hs = hillshade(z)

    buf = io.BytesIO()
    plt.imsave(buf, hs, cmap="gray", format="png")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def generate_sediment_timeline_html(snapshots, times, shape, output_html_path,
                                    vmin=None, vmax=None, max_dim=400, elevation=None,
                                    cell_size=None, sites=None):
    """Build an interactive, scrubbable heatmap animation of cumulative
    erosion/deposition over simulation time.

    snapshots: list of 1D/2D arrays = (elevation_at_step - initial_elevation).
    times:     list of simulation times matching each snapshot.
    elevation: optional list of terrain elevation arrays, one per snapshot
        (same length/order as `snapshots`), each rendered as a shaded-relief
        background underneath that frame's semi-transparent change heatmap --
        so the hillshade always matches the DEM at that exact timestep,
        instead of a single static backdrop borrowed from one point in the
        run (e.g. the final terrain) and shown behind every frame. Same
        drape-over-hillshade treatment as the static Difference Map plot
        (app/engine/io.py's plot_difference), just recomputed per frame.
    Returns the absolute-max change used for scaling, or False on failure.
    """
    try:
        if not snapshots or not times or len(snapshots) != len(times):
            logger.warning("Timeline: no snapshots to render.")
            return False
        if elevation is not None and len(elevation) != len(snapshots):
            logger.warning("Timeline: elevation snapshots length mismatch, skipping hillshade.")
            elevation = None

        # Downsample large grids so the HTML stays light.
        sr, sc = _downsample_steps(shape, max_dim)
        frames_data = [np.asarray(snap, dtype=float).reshape(shape)[::sr, ::sc]
                       for snap in snapshots]

        # One symmetric scale for every frame, so colours mean the same thing
        # throughout. It is taken from the final change at full resolution
        # (same rule as the 2D map of that change), so the last frame looks
        # exactly like the Difference Map (or Geomorphic Change map when
        # uplift was removed). Pooling every frame instead would pull the
        # limit down with the near-zero early frames.
        auto_scale = vmin is None or vmax is None
        if not auto_scale:
            cmin, cmax = vmin, vmax
        else:
            scale = symmetric_limit(snapshots[-1])
            cmin, cmax = -scale, scale

        target_shape = frames_data[0].shape
        nrows, ncols = target_shape

        # One hillshade per frame, computed from that frame's own elevation
        # snapshot, so early frames (near t=0) show the near-initial DEM and
        # late frames show the evolved DEM -- not one terrain baked in for
        # the whole animation.
        hillshade_uris = None
        if elevation is not None:
            try:
                hillshade_uris = [_hillshade_data_uri(elev, shape, target_shape)
                                  for elev in elevation]
            except Exception as e:  # the timeline still works without a backdrop
                logger.warning(f"Timeline hillshade skipped: {e}")
                hillshade_uris = None

        heatmap_opacity = 0.6 if hillshade_uris else 1.0

        def heatmap(z):
            return go.Heatmap(
                z=z,
                zmin=cmin,
                zmax=cmax,
                colorscale='RdBu',
                zsmooth='best',  # bilinear interpolation -> smooth, non-blocky map
                colorbar=dict(title='Change (m)'),
                opacity=heatmap_opacity,
                hovertemplate='col %{x}<br>row %{y}<br>Δ %{z:.3f} m<extra></extra>',
            )

        # Sized/anchored to exactly cover the heatmap's cell-centered
        # coordinate extent (-0.5 .. n-0.5) so it lines up pixel-for-pixel
        # with the (semi-transparent) heatmap drawn on top of it.
        def bg_image(uri):
            return dict(
                source=uri,
                xref="x", yref="y",
                x=-0.5, y=-0.5,
                sizex=ncols, sizey=nrows,
                xanchor="left", yanchor="top",
                sizing="stretch",
                layer="below",
            )

        frames = []
        for i in range(len(frames_data)):
            frame_kwargs = dict(data=[heatmap(frames_data[i])], name=f"{i}")
            if hillshade_uris:
                frame_kwargs["layout"] = go.Layout(images=[bg_image(hillshade_uris[i])])
            frames.append(go.Frame(**frame_kwargs))

        fig = go.Figure(data=[heatmap(frames_data[0])], frames=frames)
        # The user's sites (outline + number) on every frame: the frames only
        # replace the heatmap (trace 0), so these stay put. Site outlines are
        # in full-grid pixels; the frames are thinned by sr/sc.
        # Neutral black with a white edge (as on the 2D maps); a button
        # below shows or hides them all.
        site_traces = []
        for site in sites or []:
            rings = site.get("rings") or []
            label = f"{site['n']}. {site['name']}"
            for xs, ys in rings:
                for colour, width in (("white", 4), ("#111111", 1.8)):
                    fig.add_trace(go.Scatter(
                        x=[x / sc for x in xs], y=[y / sr for y in ys], mode="lines",
                        line=dict(color=colour, width=width), hoverinfo="text",
                        text=label, showlegend=False))
                    site_traces.append(len(fig.data) - 1)
            if rings:
                # The number badge: a point just outside the site's corner.
                fig.add_trace(go.Scatter(
                    x=[max(max(r[0]) for r in rings) / sc + 3],
                    y=[min(min(r[1]) for r in rings) / sr - 3],
                    mode="markers+text", text=[f"<b>{site['n']}</b>"], hovertext=[label],
                    hoverinfo="text", textfont=dict(color="white", size=10),
                    marker=dict(size=17, color="#111111", line=dict(color="white", width=1)),
                    showlegend=False))
                site_traces.append(len(fig.data) - 1)

        slider_steps = [
            dict(
                method="animate",
                args=[[f"{i}"],
                      dict(mode="immediate",
                           frame=dict(duration=0, redraw=True),
                           transition=dict(duration=0))],
                label=f"{times[i]:.0f}",
            )
            for i in range(len(frames_data))
        ]

        _xa, _ya = _timeline_axes(shape, frames_data[0].shape, max_dim, cell_size)
        fig.update_layout(
            title=dict(text="How the Ground Has Changed So Far"
                       "<br><span style='font-size:13px;color:gray'>Change since the start: "
                       "red = ground lowered (eroded), blue = ground raised (deposited). "
                       "Press Play or drag the slider (years).<br>"
                       + range_note(max(abs(cmin), abs(cmax)), auto=auto_scale,
                                    area="map by the end of the run")
                       + "</span>"),
            autosize=True,
            # Fixed to the map's own extent, so a site on the edge can't
            # stretch the plot past it.
            yaxis=dict(range=[frames_data[0].shape[0] - 0.5, -0.5], scaleanchor="x",
                       constrain="domain", **_ya),
            xaxis=dict(range=[-0.5, frames_data[0].shape[1] - 0.5], constrain="domain", **_xa),
            # Initial/fallback background; each frame's own layout (set
            # above) overrides this with that frame's own hillshade as the
            # slider/play moves through the animation.
            images=[bg_image(hillshade_uris[0])] if hillshade_uris else [],
            # Play/Pause sit at the bottom-left, on the slider's row, so they
            # never overlap the title.
            updatemenus=[dict(
                type="buttons",
                direction="left",
                x=0.0, y=-0.02, xanchor="left", yanchor="top",
                pad=dict(t=5, r=10),
                buttons=[
                    dict(label="▶ Play", method="animate",
                         args=[None, dict(frame=dict(duration=300, redraw=True),
                                          fromcurrent=True,
                                          transition=dict(duration=0))]),
                    dict(label="⏸ Pause", method="animate",
                         args=[[None], dict(mode="immediate",
                                            frame=dict(duration=0, redraw=False),
                                            transition=dict(duration=0))]),
                ],
            )] + ([dict(
                # One button at the top right that hides / shows the sites;
                # its label always says what a click will do.
                type="buttons", direction="down", showactive=False,
                x=1.0, y=1.0, xanchor="right", yanchor="top",
                buttons=[dict(label=SITES_BTN_HIDE, method="update",
                              args=[{"visible": False},
                                    {"updatemenus[1].buttons[0].label": SITES_BTN_SHOW},
                                    site_traces],
                              args2=[{"visible": True},
                                     {"updatemenus[1].buttons[0].label": SITES_BTN_HIDE},
                                     site_traces])],
            )] if site_traces else []),
            # Slider shifted right of the buttons so they don't overlap.
            sliders=[dict(
                active=0,
                x=0.15, len=0.85,
                currentvalue=dict(prefix="Time: "),
                pad=dict(t=50),
                steps=slider_steps,
            )],
            margin=dict(l=65, r=50, b=65, t=90),
        )

        fig.write_html(
            output_html_path,
            full_html=True,
            config={"responsive": True},
            default_width="100%",
            default_height="100%",
            post_script=_RESPONSIVE_FILL_SCRIPT,
        )
        return max(abs(cmin), abs(cmax))

    except Exception as e:
        logger.error(f"Error generating sediment timeline: {e}", exc_info=True)
        return False


# -----------------------------
# Terrain-elevation timeline animation (Plotly slider)
# -----------------------------
def generate_terrain_timeline_html(snapshots, times, shape, output_html_path, max_dim=400,
                                   cell_size=None):
    """Build an interactive, scrubbable heatmap animation of the actual
    terrain elevation surface evolving over time.

    Same slider/play interface as generate_sediment_timeline_html, but each
    frame shows absolute elevation (earth-tone colorscale, shared across all
    frames) instead of the cumulative erosion/deposition delta -- so the
    landscape itself is seen rising and eroding, not just the change map.
    Each frame is also draped over its own hillshade (computed from that
    same frame's elevation, since here the frame data *is* the DEM), so the
    relief shading always matches the terrain at that exact timestep.

    snapshots: list of 1D/2D arrays = absolute elevation at each snapshot time.
    times:     list of simulation times matching each snapshot.
    Returns True on success, or False on failure.
    """
    try:
        if not snapshots or not times or len(snapshots) != len(times):
            logger.warning("Terrain timeline: no snapshots to render.")
            return False

        # Downsample large grids so the HTML stays light.
        sr, sc = _downsample_steps(shape, max_dim)
        frames_data = [np.asarray(snap, dtype=float).reshape(shape)[::sr, ::sc]
                       for snap in snapshots]

        # Shared elevation range across the whole run so colors are
        # comparable frame-to-frame (same reasoning as the sediment
        # timeline's shared change scale).
        all_vals = np.concatenate([f[~np.isnan(f)].ravel() for f in frames_data])
        if all_vals.size:
            zmin = float(np.nanmin(all_vals))
            zmax = float(np.nanmax(all_vals))
        else:
            zmin, zmax = 0.0, 1.0
        if zmin == zmax:
            zmax = zmin + 1.0

        target_shape = frames_data[0].shape
        nrows, ncols = target_shape

        # One hillshade per frame, computed directly from that frame's own
        # (already-downsampled) elevation array -- shape == target_shape so
        # _hillshade_data_uri's internal downsample is a no-op and the
        # shading lines up pixel-for-pixel with the elevation heatmap on top
        # of it.
        hillshade_uris = None
        try:
            hillshade_uris = [_hillshade_data_uri(arr, target_shape, target_shape)
                              for arr in frames_data]
        except Exception as e:  # the timeline still works without a backdrop
            logger.warning(f"Terrain timeline hillshade skipped: {e}")
            hillshade_uris = None

        heatmap_opacity = 0.6 if hillshade_uris else 1.0

        def heatmap(z):
            return go.Heatmap(
                z=z,
                zmin=zmin,
                zmax=zmax,
                colorscale=_EARTH_COLORSCALE,
                zsmooth='best',
                opacity=heatmap_opacity,
                colorbar=dict(title='Elevation (m)'),
                hovertemplate='col %{x}<br>row %{y}<br>Elevation %{z:.3f} m<extra></extra>',
            )

        def bg_image(uri):
            return dict(
                source=uri,
                xref="x", yref="y",
                x=-0.5, y=-0.5,
                sizex=ncols, sizey=nrows,
                xanchor="left", yanchor="top",
                sizing="stretch",
                layer="below",
            )

        frames = []
        for i in range(len(frames_data)):
            frame_kwargs = dict(data=[heatmap(frames_data[i])], name=f"{i}")
            if hillshade_uris:
                frame_kwargs["layout"] = go.Layout(images=[bg_image(hillshade_uris[i])])
            frames.append(go.Frame(**frame_kwargs))

        fig = go.Figure(data=[heatmap(frames_data[0])], frames=frames)

        slider_steps = [
            dict(
                method="animate",
                args=[[f"{i}"],
                      dict(mode="immediate",
                           frame=dict(duration=0, redraw=True),
                           transition=dict(duration=0))],
                label=f"{times[i]:.0f}",
            )
            for i in range(len(frames_data))
        ]

        _xa, _ya = _timeline_axes(shape, frames_data[0].shape, max_dim, cell_size)
        fig.update_layout(
            title=dict(text="Terrain Through Time"
                       "<br><span style='font-size:13px;color:gray'>Colour shows ground height (m); "
                       "shading shows the hills and valleys. Press Play or drag the slider (years). "
                       "For the change itself, see the Erosion Timeline tab.</span>"),
            autosize=True,
            yaxis=dict(autorange="reversed", scaleanchor="x", constrain="domain", **_ya),
            xaxis=dict(constrain="domain", **_xa),
            # Initial/fallback background; each frame's own layout (set
            # above) overrides this with that frame's own hillshade.
            images=[bg_image(hillshade_uris[0])] if hillshade_uris else [],
            updatemenus=[dict(
                type="buttons",
                direction="left",
                x=0.0, y=-0.02, xanchor="left", yanchor="top",
                pad=dict(t=5, r=10),
                buttons=[
                    dict(label="▶ Play", method="animate",
                         args=[None, dict(frame=dict(duration=300, redraw=True),
                                          fromcurrent=True,
                                          transition=dict(duration=0))]),
                    dict(label="⏸ Pause", method="animate",
                         args=[[None], dict(mode="immediate",
                                            frame=dict(duration=0, redraw=False),
                                            transition=dict(duration=0))]),
                ],
            )],
            sliders=[dict(
                active=0,
                x=0.15, len=0.85,
                currentvalue=dict(prefix="Time: "),
                pad=dict(t=50),
                steps=slider_steps,
            )],
            margin=dict(l=65, r=50, b=65, t=90),
        )

        fig.write_html(
            output_html_path,
            full_html=True,
            config={"responsive": True},
            default_width="100%",
            default_height="100%",
            post_script=_RESPONSIVE_FILL_SCRIPT,
        )
        return True

    except Exception as e:
        logger.error(f"Error generating terrain timeline: {e}", exc_info=True)
        return False


# -----------------------------
# Feature-tracking timeline animation (Plotly slider)
# -----------------------------
# -----------------------------
# 2D difference map
# -----------------------------
def _difference_caption(diff_tif_path):
    """(title, subtitle) for a regenerated difference map, matching what the
    run itself drew: diff_geomorphic.tif is the uplift-removed change; diff.tif
    includes tectonic uplift when the run wrote a sibling uplift.tif."""
    from app.engine.io import DIFF_SUBTITLE, DIFF_SUBTITLE_WITH_UPLIFT, GEOMORPHIC_SUBTITLE
    if "geomorphic" in os.path.basename(diff_tif_path).lower():
        return "Geomorphic Change", GEOMORPHIC_SUBTITLE
    uplift_tif = os.path.join(os.path.dirname(diff_tif_path), "uplift.tif")
    if os.path.exists(uplift_tif):
        return "Difference Map", DIFF_SUBTITLE_WITH_UPLIFT
    return "Difference Map", DIFF_SUBTITLE


def regenerate_2d_difference_map(diff_tif_path, output_png_path, vmin=None, vmax=None,
                                 scaling="linear", show_sites=True):
    """Redraw a difference map PNG from its GeoTIFF with a new colour scale
    (vmin/vmax; None = automatic, same rule as the run) or scaling mode.
    Returns the colour-scale half-width used, or False on failure."""

    from app.engine.io import plot_difference

    if not os.path.exists(diff_tif_path):
        return False

    try:
        with rasterio.open(diff_tif_path) as src:
            data = src.read(1).astype(float)
            if src.nodata is not None:
                data[data == src.nodata] = np.nan

        # Drape over shaded relief using the sibling final.tif terrain if present.
        hillshade_elev = None
        final_tif_path = os.path.join(os.path.dirname(diff_tif_path), "final.tif")
        if os.path.exists(final_tif_path):
            try:
                with rasterio.open(final_tif_path) as fsrc:
                    fz = fsrc.read(1).astype(float)
                    if fsrc.nodata is not None:
                        fz[fz == fsrc.nodata] = np.nan
                if fz.shape == data.shape:
                    hillshade_elev = fz
            except (OSError, rasterio.errors.RasterioError) as e:
                logger.warning(f"Difference map: drawing without hillshade ({e}).")
                hillshade_elev = None

        # Same title/subtitle as the run's own Difference Map plots.
        from app.engine.map_axes import cell_size_from_tif
        title, subtitle = _difference_caption(diff_tif_path)

        return plot_difference(
            data,
            data.shape,
            title,
            output_png_path,
            vmin=vmin,
            vmax=vmax,
            scaling=scaling,
            hillshade_elev=hillshade_elev,
            subtitle=subtitle,
            cell_size=cell_size_from_tif(diff_tif_path),
            sites=load_site_outlines(os.path.dirname(diff_tif_path)) if show_sites else None,
        )

    except Exception as e:
        logger.error(f"Error regenerating difference map: {e}", exc_info=True)
        return False