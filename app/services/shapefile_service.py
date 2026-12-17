import geopandas as gpd


class ShapefileService:
    """
    Turns sites files and DEM outlines into GeoJSON for the MapView.
    Acts as a bridge ensuring UI components do not depend on data-processing logic.
    """

    @staticmethod
    def load_sites_as_geojson(file_path: str, dem_path: str = None) -> str:
        """The sites in a sites file (any format SiteTracker reads), as WGS84
        GeoJSON with each site's name, drawn the way the run will see them:
        points as small circles and lines as narrow strips. Each site also
        has `label_lng`/`label_lat`, a point inside it for its name on the
        map. Raises with a readable message when the file can't be used."""
        from app.engine.feature_tracker import read_sites
        default_crs = None
        if dem_path:
            try:
                import rasterio
                with rasterio.open(dem_path) as src:
                    default_crs = src.crs
            except Exception:
                default_crs = None
        sites = read_sites(file_path, default_crs=default_crs)
        sites = sites[["name", "geometry"]].to_crs("EPSG:4326")
        inside = sites.geometry.representative_point()
        sites["label_lng"], sites["label_lat"] = inside.x, inside.y
        return sites.to_json()

    @staticmethod
    def get_geotiff_boundary_geojson(tiff_path: str, max_dim: int = 1500) -> str | None:
        """
        Builds a WGS84 GeoJSON outline of the area a GeoTIFF actually covers
        -- the cells with data, so a clipped catchment shows its real shape
        rather than its bounding box. A full rectangle of data still gives a
        rectangle. Keeps rasterio/shapely/geopandas out of the UI layer.

        Large rasters are read at most `max_dim` cells across for speed; the
        outline is simplified by about one (read) cell so it isn't a stair
        of pixel edges.

        Returns the GeoJSON string, or None if the file cannot be read.
        """
        import numpy as np
        import rasterio
        from rasterio.enums import Resampling
        from rasterio.features import shapes
        from shapely.geometry import box, shape
        from shapely.ops import unary_union

        with rasterio.open(tiff_path) as src:
            crs = src.crs
            scale = max(1.0, max(src.height, src.width) / max_dim)
            out_shape = (max(1, round(src.height / scale)), max(1, round(src.width / scale)))
            transform = src.transform * src.transform.scale(src.width / out_shape[1],
                                                            src.height / out_shape[0])
            data = src.read(1, out_shape=out_shape, resampling=Resampling.nearest,
                            masked=True)
            valid = ~np.ma.getmaskarray(data)
            filled = np.ma.getdata(data)
            if np.issubdtype(filled.dtype, np.floating):
                valid &= np.isfinite(filled)

            if valid.all() or not valid.any():
                geom = box(*src.bounds)
            else:
                parts = [shape(g) for g, v in shapes(valid.astype(np.uint8), mask=valid,
                                                    transform=transform) if v == 1]
                cell = max(abs(transform.a), abs(transform.e))
                geom = unary_union(parts).simplify(cell, preserve_topology=True)

        gdf = gpd.GeoDataFrame({'geometry': [geom]}, crs=crs)
        if gdf.crs and gdf.crs != "EPSG:4326":
            gdf = gdf.to_crs("EPSG:4326")
        return gdf.to_json()

