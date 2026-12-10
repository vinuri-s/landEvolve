"""The DEM drainage check behind the "Water Leaves Through" hint: a
catchment sends nearly all its water to one outlet; a cone doesn't."""
import threading

import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.engine.drainage_check import check_single_outlet


def write_dem(path, z, nodata=-9999.0):
    z = np.where(np.isnan(z), nodata, z).astype("float32")
    with rasterio.open(path, "w", driver="GTiff", height=z.shape[0], width=z.shape[1], count=1,
                       dtype="float32", crs="EPSG:2193", nodata=nodata,
                       transform=from_origin(1_500_000, 5_200_000, 10, 10)) as dst:
        dst.write(z, 1)
    return str(path)


def run(path):
    """Landlab's depression rerouting recurses; give it a big stack as the app does."""
    out = {}
    threading.stack_size(64 * 1024 * 1024)
    t = threading.Thread(target=lambda: out.update(r=check_single_outlet(path)))
    t.start(); t.join()
    threading.stack_size(0)
    return out["r"]


def test_a_cone_does_not_fit_one_outlet(tmp_path):
    n = 41
    r, c = np.mgrid[0:n, 0:n]
    z = 1000.0 - np.hypot(r - n // 2, c - n // 2)
    result = run(write_dem(tmp_path / "cone.tif", z))
    assert result["share"] < 0.3
    assert not result["fits_one_outlet"]
    assert result["interior_holes"] == 0


def test_a_clipped_valley_fits_one_outlet(tmp_path):
    n = 41
    r, c = np.mgrid[0:n, 0:n]
    # Steep sides draining to the middle column, which runs down to the top row.
    z = 500.0 + 2.0 * r + 10.0 * np.abs(c - n // 2)
    z[(r == 0) & (c != n // 2)] = np.nan  # only the valley floor reaches the top edge
    z[:, :2] = np.nan
    z[:, -2:] = np.nan
    z[-2:, :] = np.nan
    z[20, 5] = np.nan  # one NoData gap inside the area
    result = run(write_dem(tmp_path / "valley.tif", z))
    assert result["share"] > 0.8  # the inner gap drains a few cells around it
    assert result["fits_one_outlet"]
    assert result["interior_holes"] == 1


def test_a_ridge_has_an_exit_each_side_and_nothing_flowing_in(tmp_path):
    """A ridge down the middle with a valley either side of it, each
    draining off its own edge: two exits of about half the area each."""
    n = 41
    r, c = np.mgrid[0:n, 0:n]
    z = 1000.0 - 5.0 * np.abs(c - n // 2) + 10.0 * np.abs(r - n // 2)
    result = run(write_dem(tmp_path / "cone.tif", z))
    assert len(result["exits"]) >= 2
    assert result["exits"][0]["share"] >= result["exits"][-1]["share"]
    assert result["inflows"] == []
    # Positions are real map coordinates (the test DEM is in New Zealand).
    assert -48 < result["exits"][0]["lat"] < -34 and 166 < result["exits"][0]["lon"] < 179


def test_a_river_entering_through_the_map_edge_is_found(tmp_path):
    """A square cut across a valley: the valley floor slopes down from the
    top edge into the area, so a river enters there from outside."""
    n = 81
    r, c = np.mgrid[0:n, 0:n]
    # 10 m cells: a valley 30 cells from the left, falling 2 m per cell
    # southwards (down the rows), with 15 m-per-cell valley sides.
    z = 1500.0 - 2.0 * r + 15.0 * np.abs(c - 30)
    result = run(write_dem(tmp_path / "valley_tile.tif", z))
    assert len(result["inflows"]) == 1
    inflow = result["inflows"][0]
    with rasterio.open(tmp_path / "valley_tile.tif") as src:
        from rasterio.warp import transform as warp
        (x,), (y,) = warp("EPSG:4326", src.crs, [inflow["lon"]], [inflow["lat"]])
        col, row = ~src.transform * (x, y)
    assert row < 2 and abs(col - 30.5) < 2
    assert inflow["depth_m"] > 100


def test_a_clipped_catchment_has_nothing_flowing_in(tmp_path):
    n = 41
    r, c = np.mgrid[0:n, 0:n]
    z = 500.0 + 2.0 * r + 10.0 * np.abs(c - n // 2)
    z[(r == 0) & (c != n // 2)] = np.nan
    z[:, :2] = z[:, -2:] = z[-2:, :] = np.nan
    assert run(write_dem(tmp_path / "valley.tif", z))["inflows"] == []
