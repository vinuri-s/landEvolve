"""Sites: what happens to specific places during a run.

A *site* is anything the user cares about -- a heritage site, a track, a
stretch of river or a terrace -- given as a polygon, a line or a point in a
shapefile, GeoPackage, KML/KMZ, GeoJSON or a CSV of coordinates. Each row of
the file is one site. Points become a small circle (SITE_POINT_RADIUS_M) and
lines a narrow strip, so every site covers some ground.

For every site the run records the erosion/deposition (tectonic uplift
removed) over time, and reports the GIS "zonal statistics" a manager needs:
how deep it was lowered, how much was buried, the volumes, how much of its
area changed by more than the change that counts, when change first reached
it, and an overall status. The results come back as a table, a map of the
sites on the whole change map, a chart of change over time, and a GeoPackage
and CSVs to open in QGIS or ArcGIS.
"""
import glob
import os
import shutil
import tempfile

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from shapely.validation import make_valid

from app.core.constants import SimulationDefaults
from app.core.logging.manager import LogManager

logger = LogManager.get_logger("engine")

# File types offered in the setup screen's file dialog.
SITE_FILE_FILTER = ("Sites (*.shp *.gpkg *.kml *.kmz *.geojson *.json *.csv);;"
                    "All files (*)")

# Column names tried, in order, for each site's name and a CSV's coordinates.
_NAME_COLUMNS = ("name", "site_name", "sitename", "site", "title", "label", "id")
_X_COLUMNS = ("lon", "long", "longitude", "lng", "x", "easting", "east")
_Y_COLUMNS = ("lat", "latitude", "y", "northing", "north")

# Status of a site at the end of the run.
STATUS_STABLE = "Stable"
STATUS_CHANGING = "Changing"
STATUS_MAJOR = "Major change"
STATUS_COLOURS = {STATUS_STABLE: "#2e8b57", STATUS_CHANGING: "#e0a030", STATUS_MAJOR: "#d1352b"}


# ---------------------------------------------------------------------------
# Reading sites
# ---------------------------------------------------------------------------
def _read_vector_robust(path):
    """Read a vector file with pyogrio, then fiona, then from a local copy
    (for cloud-storage paths GDAL can't open directly)."""
    last_err = None
    for kwargs in ({}, {"engine": "fiona"}):
        try:
            return gpd.read_file(path, **kwargs)
        except Exception as e:  # try the next reader, then a local copy
            logger.warning(f"Sites: reading {path} with "
                           f"{kwargs.get('engine', 'the default engine')} failed: {e}")
            last_err = e
    stem = os.path.splitext(path)[0]
    sidecars = glob.glob(glob.escape(stem) + ".*")
    if not sidecars:
        raise last_err
    with tempfile.TemporaryDirectory(prefix="landevolve_sites_") as tmpdir:
        local = None
        for sc in sidecars:
            dst = os.path.join(tmpdir, os.path.basename(sc))
            shutil.copy2(sc, dst)
            if os.path.normcase(sc) == os.path.normcase(path):
                local = dst
        if local is None:
            raise last_err
        return gpd.read_file(local)


def _pick_column(columns, candidates):
    lower = {str(c).lower(): c for c in columns}
    for name in candidates:
        if name in lower:
            return lower[name]
    return None


def _read_csv_points(path, default_crs):
    """A CSV with one site per row and its coordinates in lon/lat (or x/y,
    easting/northing) columns."""
    df = pd.read_csv(path)
    xcol, ycol = _pick_column(df.columns, _X_COLUMNS), _pick_column(df.columns, _Y_COLUMNS)
    if xcol is None or ycol is None:
        raise ValueError("The CSV needs a column for each coordinate, e.g. "
                         "'lon' and 'lat' (or 'x' and 'y', 'easting' and 'northing').")
    df = df.dropna(subset=[xcol, ycol])
    xs, ys = df[xcol].astype(float), df[ycol].astype(float)
    lonlat = xs.between(-180, 180).all() and ys.between(-90, 90).all()
    crs = "EPSG:4326" if lonlat else (default_crs or "EPSG:2193")
    return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(xs, ys), crs=crs)


def _site_names(gdf):
    col = _pick_column(gdf.columns, _NAME_COLUMNS)
    names = []
    for i, value in enumerate(gdf[col] if col is not None else [None] * len(gdf)):
        text = "" if value is None or (isinstance(value, float) and np.isnan(value)) else str(value).strip()
        names.append(text or f"Site {i + 1}")
    # Two sites with the same name get a number each, so rows stay distinct.
    seen = {}
    for i, n in enumerate(names):
        if names.count(n) > 1:
            seen[n] = seen.get(n, 0) + 1
            names[i] = f"{n} ({seen[n]})"
    return names


def _repair(geom):
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        try:
            geom = make_valid(geom)
        except Exception:
            geom = geom.buffer(0)
    return None if geom is None or geom.is_empty else geom


def read_sites(path, default_crs=None):
    """The sites in a file, one per row, as a GeoDataFrame with columns
    `name`, `kind` ("area", "line" or "point") and an area `geometry`, in a
    metric coordinate system (the file's own if projected, else the local
    UTM zone). Points and lines are given some ground (see module docs).
    `default_crs` is used for files without a coordinate system (else
    longitude/latitude is assumed when the numbers fit, then NZTM2000)."""
    if path.lower().endswith(".csv"):
        gdf = _read_csv_points(path, default_crs)
    else:
        gdf = _read_vector_robust(path)
        if gdf.crs is None:
            minx, miny, maxx, maxy = gdf.total_bounds
            lonlat = -180 <= minx <= 180 and -180 <= maxx <= 180 and -90 <= miny <= 90 and -90 <= maxy <= 90
            gdf = gdf.set_crs("EPSG:4326" if lonlat else (default_crs or "EPSG:2193"))
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    if gdf.empty:
        raise ValueError("The file has no sites (no shapes or points in it).")
    names = _site_names(gdf)
    if gdf.crs.is_geographic:
        gdf = gdf.to_crs(gdf.estimate_utm_crs())

    rows = []
    for name, geom in zip(names, gdf.geometry):
        geom = _repair(geom)
        if geom is None:
            continue
        kind = {"Point": "point", "MultiPoint": "point",
                "LineString": "line", "MultiLineString": "line"}.get(geom.geom_type, "area")
        if kind == "point":
            geom = geom.buffer(SimulationDefaults.SITE_POINT_RADIUS_M)
        elif kind == "line":
            geom = geom.buffer(SimulationDefaults.SITE_LINE_HALF_WIDTH_M)
        rows.append({"name": name, "kind": kind, "geometry": geom})
    if not rows:
        raise ValueError("None of the shapes in the file could be used.")
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=gdf.crs)


# ---------------------------------------------------------------------------
# Tracking
# ---------------------------------------------------------------------------
def site_status(max_lowered, max_raised, changed_share, threshold):
    """Stable: nowhere on the site changed by the change that counts.
    Major change: a large part of it did (SITE_MAJOR_AREA_SHARE), or some
    part changed by several times as much (SITE_MAJOR_FACTOR). Otherwise
    Changing."""
    largest = max(abs(max_lowered), abs(max_raised))
    if largest < threshold:
        return STATUS_STABLE
    if (changed_share >= SimulationDefaults.SITE_MAJOR_AREA_SHARE
            or largest >= SimulationDefaults.SITE_MAJOR_FACTOR * threshold):
        return STATUS_MAJOR
    return STATUS_CHANGING


# Saved with a run: the final change and terrain for the live Site Impact map.
SITES_MAP_DATA = "sites_map_data.npz"


def draw_sites_map(fig, ax, change, hillshade, shape, cell_size, outlines, threshold):
    """The Site Impact map on `ax`: the whole change map (red lowered, blue
    raised) over shaded relief, with each site outlined and numbered.
    Returns the site artists, so a live map can hide them."""
    from app.engine.io import draw_site_outlines, symmetric_limit, titled
    from app.engine.map_axes import apply_map_axes, draw_hillshade
    has_relief = hillshade is not None and np.size(hillshade) > 0
    if has_relief:
        draw_hillshade(ax, hillshade, shape)
    if change is not None:
        lim = symmetric_limit(change)
        im = ax.imshow(np.asarray(change, dtype=float).reshape(shape), cmap="RdBu",
                       vmin=-lim, vmax=lim, alpha=0.6 if has_relief else 1.0)
        fig.colorbar(im, ax=ax, extend="both", shrink=0.8,
                     label="Change in ground height (m)  —  red: lowered, blue: raised")
    artists = draw_site_outlines(ax, outlines)
    titled(ax, "Site Impact", f"Each site outlined on the map of all change; numbers "
                              f"match the table (change that counts: {threshold:g} m)")
    apply_map_axes(ax, shape, cell_size)
    return artists


class SiteTracker:
    """Records the change at every site through a run. `threshold` (m) is
    the change that counts: below it a site is unchanged."""

    def __init__(self, sites_path, raster_path, threshold, exclude=None):
        self.sites_path = sites_path
        self.raster_path = raster_path
        self.threshold = float(threshold)
        self.sites = None     # GeoDataFrame in the DEM's CRS
        self.masks = []       # one flat boolean grid mask per site
        self.skipped = []     # names of sites outside the DEM's data
        self.history = []     # one dict per site per recorded time
        self._baseline = None
        self._has_uplift = False
        with rasterio.open(raster_path) as src:
            self.transform, self.shape, crs = src.transform, src.shape, src.crs
        gdf = read_sites(sites_path, default_crs=crs)
        if crs is not None:
            gdf = gdf.to_crs(crs)
        keep_cells = None if exclude is None else ~np.asarray(exclude, dtype=bool).ravel()
        keep = []
        for i, geom in enumerate(gdf.geometry):
            # all_touched: a site smaller than a cell still gets that cell.
            mask = geometry_mask([geom], transform=self.transform, invert=True,
                                 out_shape=self.shape, all_touched=True).ravel()
            if keep_cells is not None:
                mask &= keep_cells
            if mask.any():
                self.masks.append(mask)
                keep.append(i)
            else:
                self.skipped.append(gdf["name"].iloc[i])
        self.sites = gdf.iloc[keep].reset_index(drop=True)
        if self.skipped:
            logger.warning(f"Sites outside the DEM's data, not tracked: {', '.join(self.skipped)}")

    @property
    def active(self):
        return bool(self.masks)

    def record_step(self, time, elevation, uplift=None):
        """Records each site's change since the start at `time` (years),
        with tectonic uplift removed when `uplift` is given."""
        z = np.asarray(elevation, dtype=float)
        if uplift is not None:
            self._has_uplift = True
            z = z - np.asarray(uplift, dtype=float)
        if self._baseline is None:
            self._baseline = [z[m].copy() for m in self.masks]
            self._cells = [np.flatnonzero(m) for m in self.masks]
        for name, cells, base in zip(self.sites["name"], self._cells, self._baseline):
            d = z[cells] - base
            self.history.append({
                "site": name,
                "time": float(time),
                "mean_change_m": float(d.mean()),
                "max_lowered_m": float(min(d.min(), 0.0)),
                "max_raised_m": float(max(d.max(), 0.0)),
                "largest_change_m": float(np.abs(d).max()),
                "changed_share": float((np.abs(d) >= self.threshold).mean()),
                "_lost_sum": float(d[d < 0].sum()),
                "_gained_sum": float(d[d > 0].sum()),
                # Grid cells (flat index) of the deepest lowering, highest
                # raising and largest change, to point them out on the map.
                "_low_at": int(cells[np.argmin(d)]),
                "_high_at": int(cells[np.argmax(d)]),
                "_peak_at": int(cells[np.argmax(np.abs(d))]),
            })

    def _first_affected(self, rows):
        """Years until any part of the site first changed by the threshold,
        interpolated between recorded times; None if it never did."""
        prev_t, prev_v = None, 0.0
        for r in rows:
            t, v = r["time"], r["largest_change_m"]
            if v >= self.threshold:
                if prev_t is None or v == prev_v:
                    return t
                frac = min(max((self.threshold - prev_v) / (v - prev_v), 0.0), 1.0)
                return prev_t + frac * (t - prev_t)
            prev_t, prev_v = t, v
        return None

    def _cell(self, flat):
        return [int(v) for v in divmod(int(flat), int(self.shape[1]))]

    def _spots(self, rows):
        """[row, col] of the deepest lowering, highest raising and the first
        place that changed by the threshold (None where there is none)."""
        last = rows[-1]
        first = next((r for r in rows if r["largest_change_m"] >= self.threshold), None)
        return {
            "deepest": self._cell(last["_low_at"]) if last["max_lowered_m"] < 0 else None,
            "highest": self._cell(last["_high_at"]) if last["max_raised_m"] > 0 else None,
            "first": self._cell(first["_peak_at"]) if first else None,
        }

    def summaries(self, cell_area):
        """One dict per site with its final numbers (see module docs)."""
        out = []
        for name, mask, kind in zip(self.sites["name"], self.masks, self.sites["kind"]):
            rows = [r for r in self.history if r["site"] == name]
            last = rows[-1]
            share = last["changed_share"]
            out.append({
                "site": name,
                "kind": kind,
                "status": site_status(last["max_lowered_m"], last["max_raised_m"],
                                      share, self.threshold),
                "first_affected_years": self._first_affected(rows),
                "max_lowered_m": last["max_lowered_m"],
                "max_raised_m": last["max_raised_m"],
                "mean_change_m": last["mean_change_m"],
                "volume_lost_m3": -last["_lost_sum"] * cell_area,
                "volume_deposited_m3": last["_gained_sum"] * cell_area,
                "area_changed_pct": 100.0 * share,
                "area_m2": float(mask.sum()) * cell_area,
                "spots": self._spots(rows),
            })
        return out

    # -----------------------------------------------------------------------
    def export(self, output_dir, cell_area, final_change=None, hillshade_elev=None,
               cell_size=None):
        """Writes sites_summary.csv, sites_over_time.csv, sites.gpkg (the
        sites with their numbers, for GIS), sites_map.png and
        sites_change.png. Returns a dict of the summaries, threshold and
        file paths."""
        summaries = self.summaries(cell_area)
        out = {"sites": summaries, "threshold": self.threshold, "skipped": list(self.skipped)}

        table = pd.DataFrame(summaries).drop(columns=["spots"])
        out["summary_csv"] = os.path.join(output_dir, "sites_summary.csv")
        table.round(4).to_csv(out["summary_csv"], index=False)

        over_time = pd.DataFrame([{k: v for k, v in r.items() if not k.startswith("_")}
                                  for r in self.history])
        over_time["area_changed_pct"] = 100.0 * over_time.pop("changed_share")
        out["over_time_csv"] = os.path.join(output_dir, "sites_over_time.csv")
        over_time.round(4).to_csv(out["over_time_csv"], index=False)

        out["gpkg"] = os.path.join(output_dir, "sites.gpkg")
        try:
            gdf = self.sites.drop(columns=["name"]).copy()
            for col in table.columns:
                gdf[col] = table[col].values
            gdf["change_that_counts_m"] = self.threshold
            gdf = gdf[["site"] + [c for c in gdf.columns if c not in ("site", "geometry")] + ["geometry"]]
            gdf.to_file(out["gpkg"], layer="sites", driver="GPKG")
        except Exception as e:  # the table and plots are still useful
            logger.warning(f"Sites: couldn't write sites.gpkg ({e}).")
            out["gpkg"] = None

        # What the Site Impact tab needs to draw its map live.
        out["map_data"] = None
        if final_change is not None:
            try:
                out["map_data"] = os.path.join(output_dir, SITES_MAP_DATA)
                np.savez_compressed(
                    out["map_data"],
                    change=np.asarray(final_change, dtype=np.float32).reshape(self.shape),
                    hillshade=(np.asarray(hillshade_elev, dtype=np.float32).reshape(self.shape)
                               if hillshade_elev is not None else np.zeros(0, np.float32)),
                    cell_size=np.atleast_1d(np.asarray(cell_size if cell_size is not None else 0.0,
                                                       dtype=float)))
            except Exception as e:
                logger.warning(f"Sites: couldn't save the map data ({e}).")
                out["map_data"] = None
        out["map_png"] = self._plot_map(os.path.join(output_dir, "sites_map.png"), summaries,
                                        final_change, hillshade_elev, cell_size)
        out["change_png"] = self._plot_change(os.path.join(output_dir, "sites_change.png"),
                                              summaries)
        return out

    def outlines(self):
        """Every site as {"n", "name", "rings"} in grid pixel coordinates,
        numbered in table order, for drawing on the run's maps."""
        return [{"n": n, "name": name,
                 "rings": [[[round(v, 2) for v in xs], [round(v, 2) for v in ys]]
                           for xs, ys in self._pixel_rings(geom)]}
                for n, (name, geom) in enumerate(zip(self.sites["name"], self.sites.geometry),
                                                 start=1)]

    def _pixel_rings(self, geom):
        """Outline(s) of a site in raster pixel coordinates, for plotting
        over a map drawn with imshow."""
        inv = ~self.transform
        polys = getattr(geom, "geoms", [geom])
        rings = []
        for poly in polys:
            ext = getattr(poly, "exterior", None)
            if ext is None:
                continue
            pts = [inv * xy for xy in ext.coords]
            rings.append(([p[0] - 0.5 for p in pts], [p[1] - 0.5 for p in pts]))
        return rings

    def _plot_map(self, path, summaries, final_change, hillshade_elev, cell_size):
        """The sites, outlined and numbered, on the whole map of change, so
        each one is seen in its surroundings."""
        try:
            fig, ax = plt.subplots(figsize=(12, 8))
            draw_sites_map(fig, ax, final_change, hillshade_elev, self.shape, cell_size,
                           self.outlines(), self.threshold)
            plt.tight_layout()
            plt.savefig(path, dpi=120)
            plt.close(fig)
            return path
        except Exception as e:
            logger.warning(f"Sites: couldn't draw the sites map ({e}).")
            plt.close("all")
            return None

    def _plot_change(self, path, summaries, max_lines=8):
        """Largest change at each site over time, with the change that
        counts marked; the sites that changed most when there are many."""
        try:
            order = sorted(summaries, key=lambda s: -max(abs(s["max_lowered_m"]), s["max_raised_m"]))
            shown = order[:max_lines]
            fig, ax = plt.subplots(figsize=(10, 5.5))
            number = {s["site"]: n for n, s in enumerate(summaries, start=1)}
            for s in shown:
                rows = [r for r in self.history if r["site"] == s["site"]]
                ax.plot([r["time"] for r in rows], [r["largest_change_m"] for r in rows],
                        linewidth=2, label=f"{number[s['site']]}. {s['site']}")
                if s["first_affected_years"] is not None:
                    ax.plot([s["first_affected_years"]], [self.threshold], "o",
                            color=ax.lines[-1].get_color(), markersize=6)
            ax.axhline(self.threshold, color="0.3", linestyle="--", linewidth=1.2,
                       label=f"Change that counts ({self.threshold:g} m)")
            ax.set_xlabel("Years into the run")
            ax.set_ylabel("Largest change anywhere on the site (m)")
            title = "How Much Each Site Has Changed"
            if len(order) > len(shown):
                title += f" (the {len(shown)} that changed most; all in sites_over_time.csv)"
            ax.set_title(title, fontweight="bold")
            ax.grid(True, linestyle=":", alpha=0.7)
            ax.legend(fontsize=9, loc="upper left")
            plt.tight_layout()
            plt.savefig(path, dpi=120)
            plt.close(fig)
            return path
        except Exception as e:
            logger.warning(f"Sites: couldn't draw the change chart ({e}).")
            plt.close("all")
            return None
