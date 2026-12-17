import math
import os

from PyQt6.QtWidgets import QMessageBox
from app.core.constants import (
    BoundaryModes, ComponentDataKeys, SimulationParamKeys,
    SimulationValidatorConsts as Msg,
)

class SimulationValidator:
    """
    Single Responsibility: Validates user input from the Simulation Setup view
    and manages the display of UI error messages if validation fails.
    Returns: A complete simulation configuration dictionary if valid, or None if invalid.
    """

    @staticmethod
    def validate_and_collect(parent_window,
                           input_tiff_path,
                           output_dir,
                           period_text: str,
                           time_step_text: str,
                           simulation_number: int,
                           components_list: list,
                           track_feature: bool = False,
                           feature_shapefile: str = "",
                           first_effect_threshold_text: str = "",
                           open_edges: bool = False) -> dict:

        sim_obj = {}

        # 1. Validate the input DEM the user browsed for
        if not input_tiff_path:
            QMessageBox.warning(parent_window, Msg.TITLE_MISSING, Msg.MSG_NO_DEM)
            return None

        if not os.path.exists(input_tiff_path):
            QMessageBox.warning(parent_window, Msg.TITLE_INVALID, Msg.MSG_DEM_NOT_FOUND)
            return None

        sim_obj[SimulationParamKeys.INPUT_TIFF_PATH] = input_tiff_path

        # 1b. An output folder must be chosen (pre-filled with the app's
        # default, but the user may have browsed to a different one). The
        # folder itself is created by SimulationWindow once validation passes.
        if not output_dir:
            QMessageBox.warning(parent_window, Msg.TITLE_MISSING, Msg.MSG_NO_OUTPUT)
            return None

        sim_obj[SimulationParamKeys.OUTPUT_BASE_DIR] = output_dir

        # 2. Validate Time Parameters
        try:
            period = float(period_text)
            time_step = float(time_step_text)
            # isfinite rejects "inf" and "nan", which float() accepts.
            if not (math.isfinite(period) and math.isfinite(time_step)) \
                    or period <= 0 or time_step <= 0:
                raise ValueError("Time values must be strictly positive.")
            if time_step > period:
                QMessageBox.warning(parent_window, Msg.TITLE_INVALID, Msg.MSG_STEP_TOO_LONG)
                return None

            sim_obj[SimulationParamKeys.SIMULATION_PERIOD] = period
            sim_obj[SimulationParamKeys.TIME_STEP] = time_step
        except ValueError:
            QMessageBox.warning(parent_window, Msg.TITLE_INVALID, Msg.MSG_BAD_TIMES)
            return None

        # 2b. Multi-direction flow routing (MFD, D-infinity) can't run with
        # the erosion components or depression filling, so stop before the run.
        for comp_data in components_list:
            director = str(comp_data[ComponentDataKeys.PARAMS].get("flow_director", ""))
            if "MFD" in director.upper() or "DINF" in director.upper():
                QMessageBox.warning(parent_window, Msg.TITLE_UNSUPPORTED_ROUTING,
                                    Msg.MSG_UNSUPPORTED_ROUTING.format(director))
                return None

        # 3. Add components and meta
        sim_obj[SimulationParamKeys.SIMULATION_NUMBER] = simulation_number

        sim_obj[SimulationParamKeys.SELECTED_COMPONENTS] = []
        for comp_data in components_list:
            component = comp_data[ComponentDataKeys.COMPONENT]
            sim_obj[SimulationParamKeys.SELECTED_COMPONENTS].append({
                ComponentDataKeys.COMPONENT: component,
                ComponentDataKeys.PARAMS: comp_data[ComponentDataKeys.PARAMS]
            })

        sim_obj[SimulationParamKeys.BOUNDARY_MODE] = (
            BoundaryModes.OPEN if open_edges else BoundaryModes.CATCHMENT)

        # 4. Feature Tracking
        sim_obj[SimulationParamKeys.TRACK_FEATURE] = track_feature
        if track_feature:
            if not feature_shapefile:
                QMessageBox.warning(parent_window, Msg.TITLE_MISSING, Msg.MSG_NO_SHAPEFILE)
                return None
            sim_obj[SimulationParamKeys.FEATURE_SHAPEFILE] = feature_shapefile

            # Change that counts: blank means automatic (no value is sent and
            # the run uses its defaults); anything else must be positive
            # metres, else the run falls back to automatic.
            text = (first_effect_threshold_text or "").strip()
            if text:
                try:
                    threshold = float(text)
                    if threshold <= 0:
                        raise ValueError
                    sim_obj[SimulationParamKeys.FIRST_EFFECT_THRESHOLD] = threshold
                except (ValueError, TypeError):
                    QMessageBox.warning(parent_window, Msg.TITLE_INVALID, Msg.MSG_BAD_THRESHOLD)
        else:
            sim_obj[SimulationParamKeys.FEATURE_SHAPEFILE] = None

        return sim_obj
