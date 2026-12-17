"""SimulationService's file and raster helpers: the parts the UI reaches
through the controller instead of touching the file system itself."""
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from app.services.simulation_service import SimulationService


def write_dem(path, crs, origin=(1_570_000, 5_180_000), cell=10):
    with rasterio.open(path, "w", driver="GTiff", height=20, width=30, count=1,
                       dtype="float32", crs=crs,
                       transform=from_origin(origin[0], origin[1], cell, cell)) as ds:
        ds.write(np.ones((20, 30), dtype="float32"), 1)
    return str(path)


@pytest.fixture
def service():
    return SimulationService()


def test_bounds_of_a_projected_dem_are_in_degrees(service, tmp_path):
    bounds = service.get_geotiff_bounds(write_dem(tmp_path / "nz.tif", "EPSG:2193"))
    assert 165 < bounds["west"] < bounds["east"] < 180
    assert -48 < bounds["south"] < bounds["north"] < -34


def test_bounds_are_none_without_a_crs(service, tmp_path):
    assert service.get_geotiff_bounds(write_dem(tmp_path / "nocrs.tif", None)) is None


def test_bounds_are_none_for_a_missing_file(service, tmp_path):
    assert service.get_geotiff_bounds(str(tmp_path / "missing.tif")) is None


@pytest.mark.parametrize("crs, origin, cell, unit", [
    ("EPSG:2193", (1_570_000, 5_180_000), 10, "m"),
    ("EPSG:4326", (175.0, -38.0), 0.001, "°"),
    ("EPSG:2227", (6_000_000, 2_100_000), 10, "US ft"),
    (None, (100, 100), 1, ""),
], ids=["metres", "degrees", "us-feet", "no-crs"])
def test_info_reports_the_resolution_unit(service, tmp_path, crs, origin, cell, unit):
    info = service.get_geotiff_info(write_dem(tmp_path / "dem.tif", crs, origin, cell))
    assert info["resolution_unit"] == unit


def test_prepare_output_folder_creates_nested_folders(tmp_path):
    target = tmp_path / "a" / "b"
    SimulationService.prepare_output_folder(str(target))
    assert target.is_dir()


def test_prepare_output_folder_raises_when_a_file_is_in_the_way(tmp_path):
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")
    with pytest.raises(OSError):
        SimulationService.prepare_output_folder(str(blocker / "out"))


def test_result_file_exists(tmp_path):
    plot = tmp_path / "plot.png"
    plot.write_bytes(b"")
    assert SimulationService.result_file_exists(str(plot))
    assert not SimulationService.result_file_exists(str(tmp_path / "missing.png"))
    assert not SimulationService.result_file_exists(None)
    assert not SimulationService.result_file_exists(str(tmp_path))  # a folder


@pytest.mark.parametrize("geomorphic, tif", [(False, "diff.tif"), (True, "diff_geomorphic.tif")])
def test_difference_map_redraw_picks_the_run_raster(service, tmp_path, monkeypatch, geomorphic, tif):
    import app.engine.visualization as visualization
    calls = []
    monkeypatch.setattr(visualization, "regenerate_2d_difference_map",
                        lambda src, png, **kw: calls.append((src, png, kw)) or 2.5)
    (tmp_path / tif).write_bytes(b"")
    png = str(tmp_path / "diff.png")

    result = service.regenerate_run_difference_map(str(tmp_path), png, geomorphic=geomorphic,
                                                   vmin=-1, vmax=1, scaling="symlog")
    assert result == 2.5
    assert calls == [(str(tmp_path / tif), png, {"vmin": -1, "vmax": 1, "scaling": "symlog",
                                                       "show_sites": True})]


def test_difference_map_redraw_without_its_raster_fails_quietly(service, tmp_path):
    assert service.regenerate_run_difference_map(str(tmp_path), str(tmp_path / "diff.png")) is False
