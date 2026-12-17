import os
import re
import datetime
from app.core.constants import (
    BoundaryModes, SimulationDefaults, SimulationDetailsConsts, SimulationParamKeys,
    SimulationResultKeys, SimulationStatsKeys,
)
from app.core.logging.manager import LogManager
from app.core.text_utils import humanize_pascal_case

logger = LogManager.get_logger("backend")

# A progress line for one time step, e.g. "[13:08:13] Step 3/10".
_STEP_LINE = re.compile(r"^\[(\d{2}:\d{2}:\d{2})\] Step \d+/(\d+)$")


def _num(value):
    """A number without a needless ".0" (100.0 -> 100)."""
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return value

class SimulationLogger:
    """
    Handles formatting and writing detailed simulation performance statistics
    and raw execution logs to a text file physically located in the output directory.
    """
    
    @staticmethod
    def get_formatted_details(sim_params: dict, output_data: dict) -> str:
        """The settings a run used, as text: enough to tell what was run on
        what, and to repeat it. Shared by Run Details and simulation_details.txt."""
        c = SimulationDetailsConsts
        details = [c.HEADER_RUN]
        details.append(c.LBL_SIMULATION_ID.format(sim_params.get(SimulationParamKeys.SIMULATION_NUMBER)))
        if output_data.get(SimulationResultKeys.OUTPUT_DIR):
            details.append(c.LBL_RESULTS_FOLDER.format(output_data[SimulationResultKeys.OUTPUT_DIR]))
        if output_data.get(SimulationResultKeys.SOFTWARE):
            details.append(c.LBL_SOFTWARE.format(output_data[SimulationResultKeys.SOFTWARE]))

        details.append(c.HEADER_INPUT)
        input_path = sim_params.get(SimulationParamKeys.INPUT_TIFF_PATH)
        details.append(c.LBL_DEM_FILE.format(input_path if isinstance(input_path, str) else "Unknown"))
        grid_size = output_data.get(SimulationResultKeys.GRID_SIZE)
        if grid_size:
            details.append(c.LBL_GRID.format(grid_size))
        cell = output_data.get(SimulationResultKeys.CELL_SIZE)
        if cell:
            dx, dy = cell
            details.append(c.LBL_CELL_SIZE.format(f"{dx:g} m" if dx == dy else f"{dx:g} × {dy:g} m"))
        if output_data.get(SimulationResultKeys.CRS):
            details.append(c.LBL_CRS.format(output_data[SimulationResultKeys.CRS]))
        if output_data.get(SimulationResultKeys.WAS_REPROJECTED):
            details.append(c.NOTE_REPROJECTED)
        summary = output_data.get(SimulationResultKeys.SUMMARY) or {}
        if summary.get("area_km2"):
            details.append(c.LBL_AREA.format(summary["area_km2"]))

        details.append(c.HEADER_SETTINGS)
        details.append(c.LBL_DURATION.format(_num(sim_params.get(SimulationParamKeys.SIMULATION_PERIOD))))
        details.append(c.LBL_TIME_STEP.format(_num(sim_params.get(SimulationParamKeys.TIME_STEP))))
        if output_data.get(SimulationResultKeys.TIME_STEPS):
            details.append(c.LBL_STEPS.format(output_data[SimulationResultKeys.TIME_STEPS]))
        boundary = sim_params.get(SimulationParamKeys.BOUNDARY_MODE, BoundaryModes.CATCHMENT)
        details.append(c.LBL_BOUNDARY.format(BoundaryModes.LABELS.get(boundary, boundary)))

        details.extend(SimulationLogger._feature_tracking_lines(sim_params, output_data))

        details.append(c.HEADER_PROCESSES)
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
                    c_name = (getattr(c_obj, "display_name", None)
                              or humanize_pascal_case(c_obj.name))
                else:
                    c_name = "Unknown Process"
                details.append(f"{i+1}. {c_name}")

                # Landlab's own parameter names, so a run can be repeated
                # exactly (in Landlab directly, too).
                for k, v in (comp.get('params') or {}).items():
                    details.append(f"   - {k}: {v}")

        return "\n".join(details)

    @staticmethod
    def _results_lines(output_data: dict) -> list:
        """Headline results in plain words (same numbers as the results
        banner): volumes moved, extremes, and how much of the area changed."""
        summary = output_data.get(SimulationResultKeys.SUMMARY)
        if not summary:
            return []
        c = SimulationDetailsConsts
        lines = [c.HEADER_RESULTS]
        if summary.get("uplift_removed"):
            lines.append(c.NOTE_UPLIFT_REMOVED)
        lines.append(c.LBL_ERODED.format(summary.get("eroded_volume_m3", 0.0)))
        lines.append(c.LBL_DEPOSITED.format(summary.get("deposited_volume_m3", 0.0)))
        lines.append(c.LBL_WASHED_OUT.format(summary.get("net_loss_m3", 0.0)))
        lines.append(c.LBL_MAX_LOWERING.format(summary.get("max_lowering_m", 0.0)))
        lines.append(c.LBL_MAX_RAISING.format(summary.get("max_raising_m", 0.0)))
        lines.append(c.LBL_AREA_SPLIT.format(
            summary.get("pct_eroding", 0.0), summary.get("pct_stable", 0.0),
            summary.get("stable_threshold_m", 0.0), summary.get("pct_depositing", 0.0)))
        return lines

    @staticmethod
    def _condense_log(log_messages: list) -> list:
        """The progress log without one line per time step: the run of
        "Step n/N" lines becomes a single line with when stepping started
        and ended. Every other message is kept."""
        out, first, last, total, at = [], None, None, None, None
        for line in log_messages:
            m = _STEP_LINE.match(line)
            if m:
                if first is None:
                    first, at = m.group(1), len(out)
                    out.append(None)  # placeholder, filled in below
                last, total = m.group(1), m.group(2)
                continue
            out.append(line)
        if at is not None:
            out[at] = SimulationDetailsConsts.LOG_STEPS.format(first=first, last=last, total=total)
        return out

    @staticmethod
    def _feature_tracking_lines(sim_params: dict, output_data: dict) -> list:
        """The "Sites" section: off, or the sites file, the change that
        counts and (once the run has finished) each site's result."""
        c = SimulationDetailsConsts
        lines = [c.HEADER_FEATURE_TRACKING]
        if not sim_params.get(SimulationParamKeys.TRACK_FEATURE):
            lines.append(c.VALUE_OFF)
            return lines

        shapefile = sim_params.get(SimulationParamKeys.FEATURE_SHAPEFILE)
        lines.append(c.LBL_FEATURE_SHAPEFILE.format(
            os.path.basename(shapefile) if isinstance(shapefile, str) and shapefile else "Unknown"))
        threshold = sim_params.get(SimulationParamKeys.FIRST_EFFECT_THRESHOLD)
        if threshold:
            lines.append(c.LBL_FIRST_EFFECT_THRESHOLD.format(float(threshold)))
        else:
            lines.append(c.LBL_THRESHOLD_AUTO.format(SimulationDefaults.SITE_CHANGE_THRESHOLD))

        sites = output_data.get(SimulationResultKeys.SITES)
        if isinstance(sites, dict):
            for site in sites.get("sites", []):
                first = site.get("first_affected_years")
                lines.append(c.LBL_SITE.format(
                    site=site.get("site"), status=site.get("status"),
                    first=c.LBL_SITE_FIRST.format(round(first, 1)) if first is not None else c.LBL_SITE_NEVER,
                    low=site.get("max_lowered_m", 0.0), high=site.get("max_raised_m", 0.0),
                    area=site.get("area_changed_pct", 0.0)))
            if sites.get("skipped"):
                lines.append(c.LBL_SITES_SKIPPED.format(", ".join(sites["skipped"])))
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
                c = SimulationDetailsConsts
                # 1. Settings used
                f.write(SimulationLogger.get_formatted_details(sim_params, output_data))
                f.write("\n")

                # 2. Headline results
                results = SimulationLogger._results_lines(output_data)
                if results:
                    f.write("\n".join(results) + "\n")

                # 3. Run time and memory
                f.write(c.HEADER_PERFORMANCE + "\n")
                total_time_ms = stat_data.get(SimulationStatsKeys.TOTAL_TIME, 0)
                total_time_str = str(datetime.timedelta(milliseconds=total_time_ms)).split('.')[0]
                f.write(c.LBL_TOTAL_TIME.format(total_time_str) + "\n")
                start_time = stat_data.get(SimulationStatsKeys.START_TIME)
                if isinstance(start_time, datetime.datetime):
                    # Same rule as the Run Details dialog: end = start + run time.
                    end_time = start_time + datetime.timedelta(milliseconds=total_time_ms)
                    f.write(c.LBL_STARTED.format(start_time.strftime("%Y-%m-%d %H:%M:%S")) + "\n")
                    f.write(c.LBL_FINISHED.format(end_time.strftime("%Y-%m-%d %H:%M:%S")) + "\n")
                f.write(c.LBL_PEAK_RAM.format(stat_data.get(SimulationStatsKeys.PEAK_RAM, 0)) + "\n")

                # 4. Progress log (one line for all the time steps)
                f.write(c.HEADER_LOG + "\n")
                if log_messages:
                    f.write("\n".join(SimulationLogger._condense_log(log_messages)) + "\n")
                else:
                    f.write("No logs available.\n")
                    
            logger.info(f"Log file saved to: {log_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to save log file: {e}")
            return False
