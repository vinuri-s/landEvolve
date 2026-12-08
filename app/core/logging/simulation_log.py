import os
import datetime
from app.core.constants import (
    BoundaryModes, SimulationDefaults, SimulationDetailsConsts, SimulationParamKeys,
    SimulationResultKeys, SimulationStatsKeys,
)
from app.core.logging.manager import LogManager
from app.core.text_utils import humanize_pascal_case

logger = LogManager.get_logger("backend")

class SimulationLogger:
    """
    Handles formatting and writing detailed simulation performance statistics
    and raw execution logs to a text file physically located in the output directory.
    """
    
    @staticmethod
    def get_formatted_details(sim_params: dict, output_data: dict) -> str:
        """Returns a formatted string containing simulation configuration parameters."""
        details = []
        details.append("=== Simulation Parameters ===")

        # We handle safely retrieving values that might not exist yet
        input_path = sim_params.get(SimulationParamKeys.INPUT_TIFF_PATH, 'Unknown')
        details.append(f"Input Data: {os.path.basename(input_path) if isinstance(input_path, str) else 'Unknown'}")

        details.append(f"Grid Size: {output_data.get(SimulationResultKeys.GRID_SIZE, 'Unknown')}")
        details.append(f"Duration: {sim_params.get(SimulationParamKeys.SIMULATION_PERIOD)} years")
        details.append(f"Time Step: {sim_params.get(SimulationParamKeys.TIME_STEP)} years")
        details.append(f"Simulation ID: {sim_params.get(SimulationParamKeys.SIMULATION_NUMBER)}")
        boundary = sim_params.get(SimulationParamKeys.BOUNDARY_MODE, BoundaryModes.CATCHMENT)
        details.append(SimulationDetailsConsts.LBL_BOUNDARY.format(
            BoundaryModes.LABELS.get(boundary, boundary)))

        details.extend(SimulationLogger._feature_tracking_lines(sim_params, output_data))

        details.append("\n=== Processes Used ===")
        components = sim_params.get(SimulationParamKeys.SELECTED_COMPONENTS, [])
        if not components:
            details.append("None")
        else:
            for i, comp in enumerate(components):
                c_obj = comp.get('component')
                if c_obj:
                    # Plain-language name (e.g. "Erosion & Sediment Transport"),
                    # matching what the picker/table show -- not the raw
                    # internal Landlab class name (e.g. "SpaceComponent").
                    c_name = c_obj.display_name or humanize_pascal_case(c_obj.name)
                else:
                    c_name = "Unknown Process"
                details.append(f"{i+1}. {c_name}")

                params = comp.get('params', {})
                if params:
                    for k, v in params.items():
                        details.append(f"   - {k}: {v}")

        # Space regime diagnostics
        abs_max = output_data.get(SimulationResultKeys.DIAG_ABS_MAX_CHANGE)
        dep_cells = output_data.get(SimulationResultKeys.DIAG_DEPOSITION_CELLS)
        if abs_max is not None and dep_cells is not None:
            ero_cells = output_data.get(SimulationResultKeys.DIAG_EROSION_CELLS, 0)
            max_dep = output_data.get(SimulationResultKeys.DIAG_MAX_DEPOSITION, 0.0)
            max_ero = output_data.get(SimulationResultKeys.DIAG_MAX_EROSION, 0.0)
            net = output_data.get(SimulationResultKeys.DIAG_NET_CHANGE, 0.0)
            regime = output_data.get(SimulationResultKeys.DIAG_REGIME_LABEL, "")

            details.append("\n--- SPACE REGIME DIAGNOSTIC ---")
            details.append(f"Absolute max elevation change: {abs_max:.4f} m")
            details.append(f"Deposition cells: {dep_cells}")
            details.append(f"Erosion cells: {ero_cells}")
            details.append(f"Max deposition: {max_dep:.4f} m")
            details.append(f"Max erosion: {max_ero:.4f} m")
            details.append(f"Net sediment change: {net:.4f} m")
            if regime:
                details.append(regime)
            details.append("--------------------------------")

        return "\n".join(details)

    @staticmethod
    def _feature_tracking_lines(sim_params: dict, output_data: dict) -> list:
        """The "Feature Tracking" section: off, or the shapefile, the
        first-effect threshold and (once the run has finished) when the
        feature was first affected."""
        c = SimulationDetailsConsts
        lines = [c.HEADER_FEATURE_TRACKING]
        if not sim_params.get(SimulationParamKeys.TRACK_FEATURE):
            lines.append(c.VALUE_OFF)
            return lines

        shapefile = sim_params.get(SimulationParamKeys.FEATURE_SHAPEFILE)
        lines.append(c.LBL_FEATURE_SHAPEFILE.format(
            os.path.basename(shapefile) if isinstance(shapefile, str) and shapefile else "Unknown"))
        threshold = sim_params.get(SimulationParamKeys.FIRST_EFFECT_THRESHOLD,
                                   SimulationDefaults.FIRST_EFFECT_THRESHOLD)
        lines.append(c.LBL_FIRST_EFFECT_THRESHOLD.format(float(threshold)))

        first_effect = output_data.get(SimulationResultKeys.TRACKER_FIRST_EFFECT)
        if isinstance(first_effect, dict):
            if first_effect.get("detected") and first_effect.get("time") is not None:
                lines.append(c.LBL_FIRST_AFFECTED.format(float(first_effect["time"])))
            elif first_effect.get("max_observed") is not None:
                lines.append(c.LBL_NEVER_AFFECTED.format(float(first_effect["max_observed"])))
        return lines

    @staticmethod
    def save_log_file(output_data: dict, sim_params: dict, 
                      stat_data: dict, log_messages: list) -> bool:
        """
        Saves parameters, stats, and logs to a text file in the output directory.
        Returns true if saving was successful.
        """
        output_dir = output_data.get(SimulationResultKeys.OUTPUT_DIR)
        if not output_dir or not os.path.exists(output_dir):
            return False

        log_path = os.path.join(output_dir, "simulation_details.txt")

        try:
            # encoding must be explicit: this file's content can include
            # non-ASCII characters (e.g. the SPACE regime diagnostic's "⚠️"
            # and "→"), and without it Python falls back to the platform's
            # default -- UTF-8 on macOS/Linux, but the system ANSI codepage
            # on Windows, which can't encode those characters. That raised
            # UnicodeEncodeError on the very first write, before anything
            # was flushed, leaving a 0-byte "blank" file on Windows while
            # working fine on Mac.
            with open(log_path, "w", encoding="utf-8") as f:
                # 1. Parameters
                f.write(SimulationLogger.get_formatted_details(sim_params, output_data))
                f.write("\n\n")
                
                # 2. Performance Stats
                f.write("=== Performance Statistics ===\n")
                
                total_time_ms = stat_data.get(SimulationStatsKeys.TOTAL_TIME, 0)
                total_time_str = str(datetime.timedelta(milliseconds=total_time_ms)).split('.')[0]
                f.write(f"Total Time: {total_time_str}\n")
                
                start_time = stat_data.get(SimulationStatsKeys.START_TIME)
                f.write(f"Start Time: {start_time}\n")
                # Same rule as the Run Details dialog: start + run time.
                if isinstance(start_time, datetime.datetime):
                    f.write(f"End Time: {start_time + datetime.timedelta(milliseconds=total_time_ms)}\n")
                f.write(f"Peak RAM: {stat_data.get(SimulationStatsKeys.PEAK_RAM, 0):.1f} MB\n")
                f.write(f"Final RAM: {stat_data.get(SimulationStatsKeys.FINAL_RAM, 0):.1f} MB\n")
                
                ram_readings = stat_data.get(SimulationStatsKeys.RAM_READINGS, [])
                if ram_readings:
                    avg = sum(ram_readings) / len(ram_readings)
                    f.write(f"Average RAM: {avg:.1f} MB\n")
                f.write("\n")
                
                # 3. Raw Logs
                f.write("=== Execution Log ===\n")
                if log_messages:
                    f.write("\n".join(log_messages))
                else:
                    f.write("No logs available.")
                    
            logger.info(f"Log file saved to: {log_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to save log file: {e}")
            return False
