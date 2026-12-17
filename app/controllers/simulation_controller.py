from app.services.simulation_service import SimulationService
from app.services.shapefile_service import ShapefileService

class SimulationController:
    """
    Orchestrates the Simulation Window.
    Connects the View (UI) to the Services (Business Logic) so the UI doesn't need to know about databases.
    """
    def __init__(self):
        self.sim_service = SimulationService()

    def run_simulation(self, sim_params, callback):
        return self.sim_service.run_simulation(sim_params, callback)

    def get_next_simulation_number(self, output_base_dir=None):
        return self.sim_service.get_next_simulation_number(output_base_dir)

    def load_sites_as_geojson(self, file_path: str, dem_path: str = None):
        return ShapefileService.load_sites_as_geojson(file_path, dem_path)

    def get_geotiff_boundary_geojson(self, tiff_path):
        return ShapefileService.get_geotiff_boundary_geojson(tiff_path)

    def get_geotiff_info(self, tiff_path):
        return self.sim_service.get_geotiff_info(tiff_path)

    def get_geotiff_bounds(self, tiff_path):
        return self.sim_service.get_geotiff_bounds(tiff_path)

    def check_single_outlet(self, tiff_path):
        return self.sim_service.check_single_outlet(tiff_path)

    def run_has_uplift(self, output_dir):
        return self.sim_service.run_has_uplift(output_dir)

    def generate_3d_for_run(self, output_dir, vmin=None, vmax=None, force_diff_mode=False, remove_uplift=False,
                            height_stretch=None):
        return self.sim_service.generate_3d_for_run(output_dir, vmin=vmin, vmax=vmax, force_diff_mode=force_diff_mode,
                                                    remove_uplift=remove_uplift, height_stretch=height_stretch)

    def regenerate_run_difference_map(self, output_dir, png_path, geomorphic=False, vmin=None, vmax=None,
                                      scaling="linear", show_sites=True):
        return self.sim_service.regenerate_run_difference_map(output_dir, png_path, geomorphic=geomorphic,
                                                              vmin=vmin, vmax=vmax, scaling=scaling,
                                                              show_sites=show_sites)

    def prepare_output_folder(self, output_dir):
        """Creates the run's output folder; raises OSError if it can't."""
        self.sim_service.prepare_output_folder(output_dir)

    def result_file_exists(self, path):
        return self.sim_service.result_file_exists(path)
