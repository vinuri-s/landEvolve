"""Show DEM Boundary outlines the cells that hold data, so a clipped
catchment shows its real shape instead of its bounding box."""
import json

import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import shape

from app.services.shapefile_service import ShapefileService


def write_dem(path, data, nodata=-9999.0):
    with rasterio.open(path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1],
                       count=1, dtype="float32", crs="EPSG:2193", nodata=nodata,
                       transform=from_origin(1_800_000, 5_700_000, 100, 100)) as dst:
        dst.write(data.astype("float32"), 1)


def outline(path):
    feature = json.loads(ShapefileService.get_geotiff_boundary_geojson(str(path)))["features"][0]
    return shape(feature["geometry"])


def test_full_rectangle_gives_its_bounding_box(tmp_path):
    write_dem(tmp_path / "full.tif", np.ones((40, 60)))
    geom = outline(tmp_path / "full.tif")
    assert len(geom.exterior.coords) == 5  # four corners, closed


def test_clipped_catchment_follows_the_data_not_the_box(tmp_path):
    yy, xx = np.mgrid[:80, :80]
    disc = np.hypot(yy - 40, xx - 40) < 30
    write_dem(tmp_path / "disc.tif", np.where(disc, 500.0, -9999.0))
    geom = outline(tmp_path / "disc.tif")
    # A disc fills about pi/4 of its box; the bounding box would fill all of it.
    assert 0.70 < geom.area / geom.envelope.area < 0.85


def test_nan_cells_count_as_no_data(tmp_path):
    data = np.ones((50, 50))
    data[:, 25:] = np.nan
    write_dem(tmp_path / "half.tif", data, nodata=None)
    write_dem(tmp_path / "whole.tif", np.ones((50, 50)), nodata=None)
    ratio = outline(tmp_path / "half.tif").area / outline(tmp_path / "whole.tif").area
    assert 0.45 < ratio < 0.55
