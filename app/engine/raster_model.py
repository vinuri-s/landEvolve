from landlab import RasterModelGrid
import numpy as np
import rasterio
from rasterio.warp import calculate_default_transform, reproject, Resampling
from rasterio.crs import CRS


def _utm_epsg_for(lon, lat):
    """Pick the metre-based UTM zone EPSG code covering a lon/lat centroid."""
    zone = int((lon + 180.0) // 6) + 1
    return (32600 if lat >= 0 else 32700) + zone


def read_onto_grid(path, shape, transform=None, crs=None, resampling=Resampling.bilinear):
    """Read band 1 of the raster at `path` onto the model grid.

    `shape`, `transform` and `crs` describe the grid (RasterModel's
    ``grid.shape``, ``transform`` and ``crs``). When both the raster and the
    grid have a CRS the raster is warped onto the grid, so it lines up by
    location even if its extent, resolution or projection differ. Otherwise
    it is only resized to the grid's shape (stretched to fit), which is
    right only if it already covers exactly the same area.

    Returns ``(data, warped)``: a float64 array of `shape` with NaN for
    NoData and for cells the raster doesn't cover, and whether it was warped.
    """
    with rasterio.open(path) as src:
        if src.crs is not None and crs is not None and transform is not None:
            data = np.full(shape, np.nan, dtype=np.float64)
            reproject(
                source=rasterio.band(src, 1),
                destination=data,
                src_transform=src.transform,
                src_crs=src.crs,
                src_nodata=src.nodata,
                dst_transform=transform,
                dst_crs=crs,
                dst_nodata=np.nan,
                resampling=resampling,
            )
            return data, True
        data = src.read(1, out_shape=shape, resampling=resampling).astype(np.float64)
        if src.nodata is not None:
            data[data == src.nodata] = np.nan
        return data, False


class RasterModel:
    def __init__(self, geo_tiff_file=None, shape=None, xy_spacing=None):
        if geo_tiff_file:
            self.geo_tiff_file = geo_tiff_file

            # Reproject target: only set when the source DEM is geographic (degrees).
            # The simulation physics (slopes, areas, SPACE) is in METRES, so a
            # geographic CRS (pixel spacing in degrees) would be silently wrong.
            # We reproject such inputs to the appropriate UTM zone first.
            self._dst = None  # (crs, transform, width, height) of the UTM grid

            elevation_data, self.transform, self.crs, xy_spacing = self._read_band(
                geo_tiff_file, dtype=np.float64, resampling=Resampling.bilinear
            )

            nodata_value = self._last_nodata
            if nodata_value is not None:
                elevation_data[elevation_data == nodata_value] = np.nan

            # The grid is ALWAYS built at the origin (0, 0). Do NOT offset it by
            # the projected lower-left corner: for projected CRSs (e.g. UTM/MGA)
            # the coordinates are millions of metres, and landlab's flow routing
            # degrades to garbage at that magnitude (steepest-descent gradients
            # lose precision → flow dead-ends, drainage_area collapses to ~1 cell,
            # and SPACE piles the whole sediment load into a single runaway
            # "deposition" spike). Georeferencing of outputs comes from
            # `self.transform` (the source raster), so the grid origin is
            # irrelevant to the saved GeoTIFFs.
            self.grid = RasterModelGrid(
                elevation_data.shape,
                xy_spacing=xy_spacing,
            )
            self.grid.at_node['topographic__elevation'] = elevation_data.flatten()
        else:
            self.grid = RasterModelGrid(shape, xy_spacing=xy_spacing)
            self.grid.add_zeros('node', 'topographic__elevation')

    @property
    def was_reprojected(self):
        """True when the source DEM was in degrees and was warped to UTM, so
        the grid no longer has the source file's shape or transform."""
        return getattr(self, "_dst", None) is not None

    def write_grid_reference(self, path):
        """Write the grid's elevation as a GeoTIFF with the grid's own shape,
        transform and CRS. Outputs and feature masks must be georeferenced
        from this (not the source file) when the DEM was reprojected."""
        data = self.grid.at_node['topographic__elevation'].reshape(self.grid.shape)
        profile = {
            "driver": "GTiff", "dtype": "float32", "count": 1,
            "height": self.grid.shape[0], "width": self.grid.shape[1],
            "transform": self.transform, "crs": self.crs,
            "nodata": np.nan, "compress": "lzw",
        }
        with rasterio.open(path, "w", **profile) as dst:
            dst.write(data.astype("float32"), 1)
        return path

    def _read_band(self, path, dtype, resampling):
        """Read band 1 of a raster as `dtype`, reprojecting to a metre-based UTM
        CRS if the source is geographic (degrees). Returns
        (data, transform, crs, xy_spacing), where xy_spacing is an (dx, dy)
        tuple -- pixels aren't guaranteed square, and collapsing to one value
        would silently use the wrong cell height for a non-square-pixel DEM,
        throwing off cell area, slope and drainage-area calculations. Stores
        the band's nodata value in `self._last_nodata`. Other rasters are
        put onto the resulting grid with ``read_onto_grid``.
        """
        with rasterio.open(path) as src:
            src_crs = src.crs if src.crs else None
            self._last_nodata = src.nodata

            if src_crs is None or not src_crs.is_geographic:
                data = src.read(1).astype(dtype)
                return data, src.transform, src_crs, (abs(src.res[0]), abs(src.res[1]))

            # Destination grid: the UTM zone covering the DEM's centre.
            lon = (src.bounds.left + src.bounds.right) / 2.0
            lat = (src.bounds.top + src.bounds.bottom) / 2.0
            dst_crs = CRS.from_epsg(_utm_epsg_for(lon, lat))
            dst_transform, width, height = calculate_default_transform(
                src_crs, dst_crs, src.width, src.height, *src.bounds
            )
            self._dst = (dst_crs, dst_transform, width, height)

            dst_nodata = src.nodata if src.nodata is not None else -9999.0
            self._last_nodata = dst_nodata
            data = np.full((height, width), dst_nodata, dtype=dtype)
            reproject(
                source=rasterio.band(src, 1),
                destination=data,
                src_transform=src.transform,
                src_crs=src_crs,
                dst_transform=dst_transform,
                dst_crs=dst_crs,
                src_nodata=src.nodata,
                dst_nodata=dst_nodata,
                resampling=resampling,
            )
            return data, dst_transform, dst_crs, (abs(dst_transform.a), abs(dst_transform.e))
