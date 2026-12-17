"""Sites (feature tracking): reading every supported file type, the numbers
recorded per site, and the files written for GIS."""
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString, Point, box

from app.core.constants import SimulationDefaults
from app.engine.feature_tracker import (STATUS_CHANGING, STATUS_MAJOR, STATUS_STABLE,
                                        SiteTracker, read_sites, site_status)

# A 40 x 40 grid of 10 m cells in NZTM2000, near Castle Hill.
X0, Y0, CELL, N = 1_500_000.0, 5_200_000.0, 10.0, 40


@pytest.fixture
def dem(tmp_path):
    path = tmp_path / "dem.tif"
    with rasterio.open(path, "w", driver="GTiff", height=N, width=N, count=1, dtype="float64",
                       crs="EPSG:2193", transform=from_origin(X0, Y0, CELL, CELL)) as dst:
        dst.write(np.full((N, N), 500.0), 1)
    return path


def nztm(col, row):
    """Centre of a cell (column, row from the top) in NZTM2000."""
    return X0 + (col + 0.5) * CELL, Y0 - (row + 0.5) * CELL


def sites_frame():
    return gpd.GeoDataFrame(
        {"Name": ["Pa site", "Track", "Hut"]},
        geometry=[box(*nztm(5, 15), *nztm(10, 10)),
                  LineString([nztm(20, 5), nztm(30, 5)]),
                  Point(nztm(30, 30))],
        crs="EPSG:2193")


def test_reads_a_shapefile(tmp_path):
    """A shapefile holds one kind of shape, here areas."""
    path = tmp_path / "sites.shp"
    sites_frame().iloc[[0]].to_file(path)
    sites = read_sites(str(path))
    assert list(sites["name"]) == ["Pa site"] and list(sites["kind"]) == ["area"]


@pytest.mark.parametrize("ext,driver", [(".gpkg", "GPKG"), (".geojson", "GeoJSON"),
                                        (".kml", "KML")])
def test_reads_every_vector_format(tmp_path, ext, driver):
    path = tmp_path / f"sites{ext}"
    frame = sites_frame()
    if ext in (".geojson", ".kml"):
        frame = frame.to_crs("EPSG:4326")
    frame.to_file(path, driver=driver)
    sites = read_sites(str(path))
    assert list(sites["name"]) == ["Pa site", "Track", "Hut"]
    assert list(sites["kind"]) == ["area", "line", "point"]
    assert not sites.crs.is_geographic
    # A point becomes a circle of SITE_POINT_RADIUS_M.
    r = SimulationDefaults.SITE_POINT_RADIUS_M
    assert sites.geometry.iloc[2].area == pytest.approx(np.pi * r * r, rel=0.02)


def test_reads_a_csv_of_lon_lat_points(tmp_path):
    lonlat = sites_frame().iloc[[2]].to_crs("EPSG:4326").geometry.iloc[0]
    path = tmp_path / "sites.csv"
    pd.DataFrame({"Site": ["Hut", ""], "Longitude": [lonlat.x, lonlat.x + 0.001],
                  "Latitude": [lonlat.y, lonlat.y]}).to_csv(path, index=False)
    sites = read_sites(str(path))
    assert list(sites["name"]) == ["Hut", "Site 2"]
    assert list(sites["kind"]) == ["point", "point"]


def test_reads_a_csv_of_easting_northing_in_the_dems_system(tmp_path):
    path = tmp_path / "sites.csv"
    x, y = nztm(30, 30)
    pd.DataFrame({"name": ["Hut"], "easting": [x], "northing": [y]}).to_csv(path, index=False)
    sites = read_sites(str(path), default_crs="EPSG:2193")
    assert sites.crs.to_epsg() == 2193
    assert sites.geometry.iloc[0].centroid.distance(Point(x, y)) < 0.01


def test_a_csv_without_coordinates_explains_itself(tmp_path):
    path = tmp_path / "sites.csv"
    pd.DataFrame({"name": ["Hut"], "where": ["here"]}).to_csv(path, index=False)
    with pytest.raises(ValueError, match="lon"):
        read_sites(str(path))


def test_status_rules():
    t = 0.1
    assert site_status(-0.05, 0.02, 0.0, t) == STATUS_STABLE
    assert site_status(-0.2, 0.0, 0.1, t) == STATUS_CHANGING
    assert site_status(-0.2, 0.0, 0.3, t) == STATUS_MAJOR      # a quarter or more changed
    assert site_status(-0.6, 0.0, 0.01, t) == STATUS_MAJOR     # five times the threshold


def test_tracks_each_site_and_writes_gis_files(tmp_path, dem):
    path = tmp_path / "sites.gpkg"
    sites_frame().to_file(path, driver="GPKG")
    tracker = SiteTracker(str(path), str(dem), threshold=0.1)
    assert tracker.active and len(tracker.masks) == 3

    z0 = np.full(N * N, 500.0)
    pa = tracker.masks[0]
    tracker.record_step(0.0, z0)
    for t, cut in ((10.0, 0.05), (20.0, 0.15), (30.0, 0.3)):
        z = z0.copy()
        z[pa] -= cut             # the Pa site is lowered evenly
        tracker.record_step(t, z)

    out = tracker.export(str(tmp_path), cell_area=CELL * CELL,
                         final_change=(z - z0), hillshade_elev=z, cell_size=CELL)
    by_name = {s["site"]: s for s in out["sites"]}
    pa_site = by_name["Pa site"]
    assert pa_site["status"] == STATUS_MAJOR
    assert pa_site["max_lowered_m"] == pytest.approx(-0.3)
    assert pa_site["area_changed_pct"] == pytest.approx(100.0)
    # 0.1 m is crossed halfway between year 10 (0.05 m) and year 20 (0.15 m).
    assert pa_site["first_affected_years"] == pytest.approx(15.0)
    assert pa_site["volume_lost_m3"] == pytest.approx(0.3 * pa.sum() * CELL * CELL)
    assert by_name["Hut"]["status"] == STATUS_STABLE
    assert by_name["Hut"]["first_affected_years"] is None

    gis = gpd.read_file(out["gpkg"], layer="sites")
    assert list(gis["site"]) == ["Pa site", "Track", "Hut"]
    assert gis.crs.to_epsg() == 2193
    assert {"status", "first_affected_years", "volume_lost_m3"} <= set(gis.columns)
    assert len(pd.read_csv(out["over_time_csv"])) == 4 * 3
    assert out["map_png"] and out["change_png"]


def test_sites_outside_the_data_are_listed_not_tracked(tmp_path, dem):
    far = gpd.GeoDataFrame({"Name": ["Far away"]}, geometry=[Point(X0 - 5000, Y0 + 5000)],
                           crs="EPSG:2193")
    frame = gpd.GeoDataFrame(pd.concat([sites_frame(), far], ignore_index=True), crs="EPSG:2193")
    path = tmp_path / "sites.gpkg"
    frame.to_file(path, driver="GPKG")
    nodata = np.zeros(N * N, dtype=bool)
    tracker = SiteTracker(str(path), str(dem), threshold=0.1, exclude=nodata)
    assert tracker.skipped == ["Far away"]
    assert list(tracker.sites["name"]) == ["Pa site", "Track", "Hut"]


def test_setup_map_gets_the_sites_as_the_run_sees_them(tmp_path, dem):
    import json
    from app.services.shapefile_service import ShapefileService
    path = tmp_path / "sites.kml"
    sites_frame().to_crs("EPSG:4326").to_file(path, driver="KML")
    data = json.loads(ShapefileService.load_sites_as_geojson(str(path), str(dem)))
    assert [f["properties"]["name"] for f in data["features"]] == ["Pa site", "Track", "Hut"]
    # Points and lines arrive as areas, so the map can draw them.
    assert {f["geometry"]["type"] for f in data["features"]} == {"Polygon"}
    # Each has a point inside it for its name on the map.
    assert all({"label_lng", "label_lat"} <= set(f["properties"]) for f in data["features"])


def test_sites_are_drawn_on_the_runs_maps_and_timeline(tmp_path, dem):
    import json
    from app.engine.io import (SITE_OUTLINES_FILE, load_site_outlines, plot_difference,
                               plot_erosion_and_deposition_separately)
    from app.engine.visualization import generate_sediment_timeline_html
    path = tmp_path / "sites.gpkg"
    sites_frame().to_file(path, driver="GPKG")
    outlines = SiteTracker(str(path), str(dem), threshold=0.1).outlines()

    # Numbered in table order, outlined where the site is on the grid.
    assert [(o["n"], o["name"]) for o in outlines] == [(1, "Pa site"), (2, "Track"), (3, "Hut")]
    xs, ys = outlines[0]["rings"][0]
    assert 4 <= min(xs) and max(xs) <= 11 and 9 <= min(ys) and max(ys) <= 16

    # Saved with the results, and read back for a redrawn map.
    (tmp_path / SITE_OUTLINES_FILE).write_text(json.dumps(outlines), encoding="utf-8")
    assert load_site_outlines(str(tmp_path)) == outlines
    assert load_site_outlines(str(tmp_path / "nowhere")) is None

    change = np.linspace(-1, 1, N * N)
    plot_difference(change, (N, N), "Difference", str(tmp_path / "d.png"), sites=outlines)
    plot_erosion_and_deposition_separately(change, (N, N), str(tmp_path / "s.png"), sites=outlines)
    assert (tmp_path / "d.png").exists() and (tmp_path / "s.png").exists()

    html = tmp_path / "t.html"
    generate_sediment_timeline_html([change * 0, change], [0, 100], (N, N), str(html),
                                    sites=outlines)
    text = html.read_text(encoding="utf-8")
    assert "1. Pa site" in text and "3. Hut" in text
    # One button that hides the sites and relabels itself to "Show sites".
    assert text.count('"label":"Hide sites"') == 1 and text.count('"label":"Show sites"') == 0
    assert '"updatemenus[1].buttons[0].label":"Show sites"' in text and '"args2"' in text


def test_sites_lie_on_the_3d_terrain(tmp_path, dem):
    import json
    import shutil
    from app.engine.io import SITE_OUTLINES_FILE
    from app.engine.visualization import generate_3d_comparison_html
    path = tmp_path / "sites.gpkg"
    sites_frame().to_file(path, driver="GPKG")
    outlines = SiteTracker(str(path), str(dem), threshold=0.1).outlines()
    run = tmp_path / "run"
    run.mkdir()
    shutil.copy(dem, run / "final.tif")
    (run / SITE_OUTLINES_FILE).write_text(json.dumps(outlines), encoding="utf-8")

    html = run / "3d.html"
    assert generate_3d_comparison_html(str(dem), str(run / "final.tif"), str(html)) is not False
    text = html.read_text(encoding="utf-8")
    assert '"name":"Sites"' in text and "1. Pa site" in text
