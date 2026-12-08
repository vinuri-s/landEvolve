import abc
import inspect
import json
import os
import numpy as np
import ast

from landlab.components import (
    FlowAccumulator,
    LakeMapperBarnes,
    Space,
    SpaceLargeScaleEroder,
    DepthDependentDiffuser,
    LithoLayers,
)

from app.core.logging.manager import LogManager
from app.engine.raster_model import read_onto_grid
from app.engine.space_fix import patch_space_large_scale_eroder

logger = LogManager.get_logger("engine")

# Root-cause fix for a confirmed Landlab bug (see space_fix.py for the full
# explanation): replaces the compiled inner loop's exact-equality edge case
# with a corrected, numba-compiled equivalent. Safe no-op if numba isn't
# installed -- the _clamp_space_outliers() guard below still protects
# against it either way. Logged so the engine log always shows which path
# was active (the fix, or only the guard).
if patch_space_large_scale_eroder():
    logger.info("SPACE fix: numba-corrected _sequential_ero_depo active "
                "(root-cause fix for landlab/landlab#1901-family bug).")
else:
    logger.warning("SPACE fix: numba not installed -- using Landlab's original "
                   "_sequential_ero_depo, protected only by the statistical outlier "
                   "guard (_clamp_space_outliers). Install numba for the root-cause fix.")


# =========================================================
# BASE
# =========================================================

class SimulationComponent(abc.ABC):

    def __init__(self, grid):
        self.grid = grid

    @abc.abstractmethod
    def run(self, dt: float):
        pass

    def _add_field_if_missing(self, name, value, at="node"):
        if name not in self.grid[at]:
            self.grid.add_field(name, value, at=at)


def _load_rate_raster(grid, path, fallback, label, transform=None, crs=None):
    """Per-node rate field (uplift, precipitation) from a raster, for the
    Spatial modes. The raster is warped onto the grid by its georeferencing
    (``transform``/``crs`` are the grid's, from RasterModel) and only
    stretched to the grid's shape when it or the grid has no CRS. NoData and
    cells the raster doesn't cover take the raster's mean. Any failure falls
    back to the uniform value `fallback`."""
    n = grid.number_of_nodes
    if not path or not os.path.exists(path):
        logger.warning(f"{label}: raster not found; using the uniform value {fallback:g}.")
        return np.full(n, fallback, dtype=float)
    try:
        data, warped = read_onto_grid(path, grid.shape, transform=transform, crs=crs)
    except Exception as e:  # unreadable / unsupported raster: run with the uniform value
        logger.warning(f"{label}: raster load failed ({e}); using the uniform value {fallback:g}.")
        return np.full(n, fallback, dtype=float)
    if not warped:
        logger.warning(f"{label}: {os.path.basename(path)} could not be placed by its "
                       "georeference (the raster or the DEM has no CRS); stretched it to "
                       "the grid's shape instead.")
    flat = data.flatten()
    if np.isnan(flat).any():
        if np.isfinite(flat).any():
            fill = float(np.nanmean(flat))
        else:
            logger.warning(f"{label}: {os.path.basename(path)} has no data over the model "
                           f"area; using the uniform value {fallback:g}.")
            fill = fallback
        flat = np.where(np.isnan(flat), fill, flat)
    return flat


# =========================================================
# TECTONICS
# =========================================================

class TectonicsComponent(SimulationComponent):
    """
    Applies rock uplift to the landscape each step, the tectonic forcing that
    competes with erosion to build relief. Landlab has no dedicated uplift
    component — the idiomatic approach is to add ``uplift_rate * dt`` to the
    elevation field — so this is custom logic, consistent with how the rest of
    the engine is structured.

    Two modes (long-term forcing):

    * **Uniform** — constant block uplift: every core node rises at
                    ``uplift_rate`` (length/time).
    * **Spatial** — per-node uplift rate from a raster (warped onto the grid),
                    for differential / tilted uplift across the domain.

    Correctness details:

    * Only **core nodes** are uplifted; boundary/outlet nodes stay fixed as base
      level, so relief actually grows (uplifting everything just raises base
      level).
    * When a bedrock field exists (SPACE / diffuser), **both
      ``bedrock__elevation`` and ``topographic__elevation`` are raised** by
      ``uplift_rate * dt``, since ``topographic = bedrock + soil`` — uplifting
      only the surface would corrupt the soil/bedrock budget.

    Runs near the **end** of each step (after erosion), following the standard
    landlab SPACE convention (erode, then uplift).
    """

    def __init__(self, grid, **params):
        super().__init__(grid)

        self.mode = str(params.get("mode", "Uniform")).strip()
        self.uplift_rate = float(params.get("uplift_rate", 0.0))

        n = grid.number_of_nodes
        if self.mode == "Spatial":
            # grid_transform / grid_crs are injected by the runner (the
            # model grid's georeference) so the raster is warped into place.
            self._rate_field = _load_rate_raster(
                grid, params.get("uplift_raster"), self.uplift_rate, "TectonicsComponent",
                transform=params.get("grid_transform"), crs=params.get("grid_crs"))
        else:
            self._rate_field = np.full(n, self.uplift_rate, dtype=float)

    def run(self, dt):
        if dt <= 0:
            return
        core = self.grid.core_nodes
        du = self._rate_field[core] * dt
        self.grid.at_node["topographic__elevation"][core] += du
        # Keep the rock column consistent with the surface for the SPACE budget.
        if "bedrock__elevation" in self.grid.at_node:
            self.grid.at_node["bedrock__elevation"][core] += du

        # Accumulate total applied uplift so the post-run difference map can be
        # corrected (final - initial - uplift = the geomorphic erosion signal).
        if not hasattr(self.grid, "_cumulative_uplift"):
            self.grid._cumulative_uplift = np.zeros(self.grid.number_of_nodes, dtype=float)
        self.grid._cumulative_uplift[core] += du


# =========================================================
# PRECIPITATION
# =========================================================

class PrecipitationComponent(SimulationComponent):
    """
    Sets the runoff field (`water__unit_flux_in`) that FlowAccumulator converts
    to `surface_water__discharge`, so climate controls erosion. This is the
    clean, physically-correct insertion point: it writes the *base* runoff each
    step (before FlowAccumulator routes it), and any vegetation runoff
    multiplier composes on top.

    The modes are chosen for the **long-term** nature of these simulations
    (dt of years-to-millennia, far larger than individual storms), so they
    represent *effective* climate forcing rather than sub-timestep storms:

    * **Uniform**    — constant effective precipitation over the whole grid
                       (the standard LEM baseline).
    * **Spatial**    — per-node effective precipitation from a (mean-annual)
                       rainfall raster, warped onto the grid: orographic /
                       spatial gradients, constant in time.
    * **Stochastic** — inter-period climate variability: each timestep draws a
                       mean precipitation from a gamma distribution (mean =
                       `precipitation`, coefficient of variation = `variability`),
                       producing wet/dry periods that drive episodic erosion.
                       (Aggregating sub-storm events is meaningless when
                       dt >> storm scale — it averages out — so we model
                       variability at the timestep scale instead.)
    * **Trend**      — deterministic climate change: precipitation varies
                       linearly from `precipitation` to `final_precipitation`
                       over the simulation (e.g. progressive drying/wetting).

    Effective runoff = precipitation x runoff_coefficient, in the same units as
    FlowAccumulator's `runoff_rate` (default 1.0 reproduces prior behaviour),
    so existing K_sed/K_br calibration stays valid.
    """

    def __init__(self, grid, **params):
        super().__init__(grid)

        self.mode = str(params.get("mode", "Uniform")).strip()
        self.precip = float(params.get("precipitation", 1.0))
        self.coeff = float(params.get("runoff_coefficient", 1.0))
        self.final_precip = float(params.get("final_precipitation", self.precip))
        self.variability = float(params.get("variability", 0.0))
        # Injected by the runner so Trend mode knows the full simulation length.
        self.total_time = float(params.get("total_time", 0.0))
        self._elapsed = 0.0

        seed = params.get("random_seed", None)
        try:
            self._rng = np.random.default_rng(int(seed)) if seed not in (None, "", 0, "0") else np.random.default_rng()
        except (ValueError, TypeError):
            self._rng = np.random.default_rng()

        if "water__unit_flux_in" not in grid.at_node:
            grid.add_ones("water__unit_flux_in", at="node")

        # Static per-node spatial field (Spatial mode only); other modes are
        # spatially uniform and computed per step.
        self._spatial = _load_rate_raster(
            grid, params.get("precipitation_raster"), self.precip, "PrecipitationComponent",
            transform=params.get("grid_transform"), crs=params.get("grid_crs"),
        ) if self.mode == "Spatial" else None

        self._apply(self._field_for_now())

    def _apply(self, field):
        # `_base_runoff` is the climate signal the vegetation multiplier rides on.
        self.grid._base_runoff = np.array(field, dtype=float)
        self.grid.at_node["water__unit_flux_in"][:] = field

    def _field_for_now(self):
        """Per-node runoff field for the current simulation state."""
        n = self.grid.number_of_nodes
        if self.mode == "Spatial":
            return self._spatial * self.coeff

        if self.mode == "Trend":
            frac = min(self._elapsed / self.total_time, 1.0) if self.total_time > 0 else 0.0
            rate = self.precip + (self.final_precip - self.precip) * frac
        elif self.mode == "Stochastic":
            rate = self._stochastic_rate()
        else:  # Uniform
            rate = self.precip

        return np.full(n, max(rate, 0.0) * self.coeff, dtype=float)

    def _stochastic_rate(self):
        """Draw a timestep mean precipitation from a gamma distribution with the
        given mean and coefficient of variation (gamma keeps it non-negative)."""
        cv = self.variability
        if cv <= 0 or self.precip <= 0:
            return self.precip
        shape = 1.0 / (cv * cv)
        scale = self.precip * cv * cv
        return float(self._rng.gamma(shape, scale))

    def run(self, dt):
        self._elapsed += dt
        self._apply(self._field_for_now())


# =========================================================
# BASE SPACE
# =========================================================

class BaseSpaceComponent(SimulationComponent):
    """Shared wrapper around a Landlab SPACE eroder (``Space`` or
    ``SpaceLargeScaleEroder``, set by the subclass as ``eroder_class``).

    Each step it clips negative soil, pushes lithology/vegetation-adjusted
    erodibility into the eroder, runs it, then reverts any node hit by the
    known Landlab numerical blow-up (see _clamp_space_outliers). Parameters
    the eroder doesn't accept (e.g. ``soil_depth``, ``lithology_type``,
    ``geology_file``) are filtered out against its signature.
    """

    eroder_class = None  # set by subclasses

    def __init__(self, grid, **params):
        super().__init__(grid)

        self._ensure_fields(params.get("soil_depth", 1.0))

        valid = inspect.signature(self.eroder_class.__init__).parameters
        safe_params = {k: v for k, v in params.items() if k in valid}

        self.space = self.eroder_class(grid, **safe_params)

        # Store base erodibility for lithology/vegetation scaling each step.
        # These are the user-configured values before any modifier is applied.
        self._base_K_br = float(params.get("K_br", 1e-5))
        self._base_K_sed = float(params.get("K_sed", 1e-3))

    def run(self, dt):
        self._clip_soil()
        _apply_litho_veg_to_space(self)

        z_before = self.grid.at_node["topographic__elevation"].copy()
        br_before = self.grid.at_node["bedrock__elevation"].copy()
        H_before = self.grid.at_node["soil__depth"].copy()

        self.space.run_one_step(dt)

        _log_space_fix_diagnostics(self.grid.shape[1])
        _clamp_space_outliers(self.grid, z_before, br_before, H_before)

    def _clip_soil(self):
        np.clip(
            self.grid.at_node["soil__depth"],
            0,
            None,
            out=self.grid.at_node["soil__depth"],
        )

    def _ensure_fields(self, soil_depth=1.0):

        if "soil__depth" not in self.grid.at_node:
            self._add_field_if_missing(
                "soil__depth",
                np.full(self.grid.number_of_nodes, soil_depth),
                at="node"
            )

        if "bedrock__elevation" not in self.grid.at_node:
            self.grid.at_node["bedrock__elevation"] = (
                self.grid.at_node["topographic__elevation"]
                - self.grid.at_node["soil__depth"]
            )

    def _apply_vegetation(self, K_br, K_sed):
        if not hasattr(self.grid, '_veg_K_br_mult'):
            return K_br, K_sed

        n = self.grid.number_of_nodes

        if isinstance(K_br, np.ndarray):
            K_br_eff = K_br.copy()
        else:
            K_br_eff = np.full(n, float(K_br))

        if isinstance(K_sed, np.ndarray):
            K_sed_eff = K_sed.copy()
        else:
            K_sed_eff = np.full(n, float(K_sed))

        K_br_eff *= self.grid._veg_K_br_mult
        K_sed_eff *= self.grid._veg_K_sed_mult

        return K_br_eff, K_sed_eff


def _apply_litho_veg_to_space(comp):
    """
    Combine lithology (per-node bedrock erodibility) and vegetation
    multipliers, then push the effective K_sed / K_br into the wrapped
    Landlab eroder for this timestep.

    - Bedrock erodibility K_br is driven by lithology (grid 'K_sp' field,
      maintained in-place by LithoLayers) when present, else the scalar
      user param.
    - Sediment erodibility K_sed is derived from K_br using the user's
      configured K_sed:K_br ratio, so the modeller's intended relationship
      is preserved instead of a hard-coded factor.
    - Vegetation multipliers (if any) are applied on top, per node.

    If neither lithology nor vegetation is active, the eroder's own
    initialised K arrays are left untouched.
    """
    grid = comp.grid
    has_litho = "K_sp" in grid.at_node
    has_veg = hasattr(grid, "_veg_K_br_mult")

    if not (has_litho or has_veg):
        return

    if has_litho:
        K_br_base = grid.at_node["K_sp"]
        ratio = (comp._base_K_sed / comp._base_K_br) if comp._base_K_br else 1.0
        K_sed_base = K_br_base * ratio
    else:
        K_br_base = comp._base_K_br
        K_sed_base = comp._base_K_sed

    K_br, K_sed = comp._apply_vegetation(K_br_base, K_sed_base)
    comp.space._K_br = K_br
    comp.space._K_sed = K_sed


def _clamp_space_outliers(grid, z_before, br_before, H_before):
    """Guard against a known Landlab SPACE bug (both ``Space`` and
    ``SpaceLargeScaleEroder``): the soil-depth update picks between two
    branches of a closed-form solution using an *exact* floating-point
    equality check (``depo_rate == K_sed * Q**m_sp * slope``) meant to catch
    a genuine mathematical singularity in the "no blowup" branch. On a node
    that is merely extremely close to (not bit-identical to) that singular
    point -- which happens routinely on gently-sloping, near-graded terrain,
    where a node's deposition rate naturally sits close to its erosion
    capacity -- the check misses, the singular branch runs anyway, and it
    divides by a near-zero number. That produces an enormous but *finite*
    elevation change (observed: up to ~1.7e11 m in one step), isolated to a
    tiny handful of nodes, while the rest of the domain is fine. This is an
    upstream Landlab bug (confirmed still present in the current landlab
    GitHub master, and in the same family as their own open, unfixed issue
    landlab/landlab#1901) -- not something in this codebase, and not
    something we can safely patch (the hot path is compiled Cython).

    There's no way to recover the "correct" value Landlab should have
    produced without re-deriving its entire downstream sediment-propagation
    cascade, so this suppresses the corrupted step at the affected node(s)
    instead: revert topography, bedrock, and soil depth to their pre-step
    values there (keeping the three fields mutually consistent, since SPACE
    recomputes elevation as bedrock + soil every step) and zero the
    diagnostic flux fields so reported erosion/deposition don't show a
    phantom spike either.

    Outlier detection is a robust, self-calibrating threshold: this bug's
    spikes are many orders of magnitude beyond any legitimate elevation
    change, so comparing against a large multiple of this step's own 99.9th
    percentile change reliably catches only genuine artifacts, never real
    (even if unusually fast) erosion or deposition.

    Returns the number of nodes reverted.
    """
    z = grid.at_node["topographic__elevation"]
    br = grid.at_node["bedrock__elevation"]
    H = grid.at_node["soil__depth"]

    core = grid.core_nodes
    delta = z[core] - z_before[core]
    abs_delta = np.abs(delta)

    finite = abs_delta[np.isfinite(abs_delta)]
    if finite.size == 0:
        return 0

    p999 = np.percentile(finite, 99.9)
    # Absolute floor (1 m/step) so a near-all-zero step doesn't make the
    # threshold collapse to ~0 and start flagging ordinary small changes.
    threshold = max(p999 * 1000.0, 1.0)

    bad_local = (~np.isfinite(delta)) | (abs_delta > threshold)
    n_bad = int(np.sum(bad_local))
    if n_bad == 0:
        return 0

    bad_nodes = core[bad_local]
    z[bad_nodes] = z_before[bad_nodes]
    br[bad_nodes] = br_before[bad_nodes]
    H[bad_nodes] = H_before[bad_nodes]

    for field in ("sediment__erosion_flux", "sediment__deposition_flux", "bedrock__erosion_flux"):
        if field in grid.at_node:
            grid.at_node[field][bad_nodes] = 0.0

    # Report actual (row, col) + magnitude for a few flagged nodes -- concrete
    # evidence for diagnosing this further, instead of only a bare count.
    bad_deltas = delta[bad_local]
    order = np.argsort(-np.abs(bad_deltas))[:min(n_bad, 5)]
    ncols = grid.shape[1]
    locations = ", ".join(
        f"(row {bad_nodes[i] // ncols}, col {bad_nodes[i] % ncols}, "
        f"Δz={bad_deltas[i]:.3g}m)"
        for i in order
    )
    logger.warning(f"SPACE outlier guard: reverted {n_bad} node(s) with non-physical "
                   "elevation change this step (known Landlab SPACE numerical edge "
                   f"case, see landlab/landlab#1901). Worst: {locations}")
    return n_bad


def _log_space_fix_diagnostics(grid_ncols):
    """Log how often each corrected pathway in space_fix.py's numba
    replacement fired this step (only when non-zero, to avoid log spam).

    Also logs which code branch produced any notably large (>1 m) single-
    step soil change. The linear branches (thickness limit, slope<=0, zero
    entrainment) only add settled sediment, so a large value there is the
    model's prediction for a pit or flat receiving a lot of sediment. A
    large jump from the exp/log formulas would instead be worth
    investigating as a numerical problem. (Only SpaceLargeScaleEroder is
    patched; a Space run never records anything here.)
    """
    from app.engine.space_fix import get_and_reset_diag_counts, get_and_reset_diag_samples
    counts = get_and_reset_diag_counts()
    if any(counts.values()):
        logger.info(f"SPACE fix diagnostics: {counts}")

    samples = get_and_reset_diag_samples(grid_ncols)
    for s in samples:
        logger.info(f"SPACE large-Δstep: (row {s['row']}, col {s['col']}) "
                    f"ΔH={s['delta_H']:.3g}m slope={s['slope']:.4g} via [{s['branch']}]")


# =========================================================
# VEGETATION
# =========================================================

class VegetationComponent(SimulationComponent):
    """
    Class-based vegetation component supporting static and scheduled-transition modes.

    vegetation_classes: dict {int class_id: {name, K_sed_multiplier, K_br_multiplier,
                                              linear_diffusivity_multiplier, runoff_multiplier}}
    vegetation_mode: 'Static' | 'Transition'
    static_class_id: int  (initial class for Static mode; fallback in Transition mode
                           when no transitions are defined)
    transitions: list of {source_class_id, target_class_id, year}  (Transition mode only).
                 The grid is initialised to the source class of the earliest transition.
                 All nodes carrying source_class_id flip to target_class_id once simulated
                 time reaches `year` -- independent of the run's Time Step, so changing dt
                 never shifts when a transition actually fires.
    """

    def __init__(self, grid, vegetation_classes, **kwargs):
        super().__init__(grid)

        self.mode = kwargs.get('vegetation_mode', 'Static')
        self.classes = {int(k): v for k, v in vegetation_classes.items()}

        default_class_id = next(iter(self.classes), 0)
        self.static_class_id = int(kwargs.get('static_class_id', default_class_id))

        transitions_raw = kwargs.get('transitions', [])
        if isinstance(transitions_raw, str):
            try:
                transitions_raw = json.loads(transitions_raw)
            except (json.JSONDecodeError, TypeError):
                transitions_raw = []
        self.transitions = [
            {
                'source_class_id': int(t.get('source_class_id', 0)),
                'target_class_id': int(t.get('target_class_id', 0)),
                'year': float(t.get('year', 0)),
            }
            for t in transitions_raw
        ]

        self.current_timestep = 0
        # Simulated time elapsed (years), not a step count -- transitions are
        # scheduled by year, so they fire at the right simulated time
        # regardless of what Time Step the run uses.
        self._elapsed_time = 0.0
        self._applied_transitions = set()

        n = grid.number_of_nodes
        # In Transition mode the grid starts with the source class of the
        # earliest-scheduled transition (not static_class_id, which is unused
        # in this mode and often left at a default that doesn't match).
        if self.mode == 'Transition' and self.transitions:
            earliest = min(self.transitions, key=lambda t: t['year'])
            initial_class_id = earliest['source_class_id']
        else:
            initial_class_id = self.static_class_id
        grid._veg_class_grid = np.full(n, initial_class_id, dtype=int)

        grid._veg_K_sed_mult = np.ones(n)
        grid._veg_K_br_mult = np.ones(n)
        grid._veg_D_mult = np.ones(n)

        if "water__unit_flux_in" in grid.at_node:
            grid._base_runoff = np.array(grid.at_node["water__unit_flux_in"], dtype=float)
        else:
            grid._base_runoff = np.ones(n, dtype=float)

        self._update_multipliers()

    def _update_multipliers(self):
        veg_grid = self.grid._veg_class_grid
        n = len(veg_grid)

        K_sed = np.ones(n)
        K_br = np.ones(n)
        D = np.ones(n)
        runoff = np.ones(n)

        for cls_id, cls_params in self.classes.items():
            mask = veg_grid == cls_id
            if mask.any():
                K_sed[mask] = cls_params.get('K_sed_multiplier', 1.0)
                K_br[mask] = cls_params.get('K_br_multiplier', 1.0)
                D[mask] = cls_params.get('linear_diffusivity_multiplier', 1.0)
                runoff[mask] = cls_params.get('runoff_multiplier', 1.0)

        self.grid._veg_K_sed_mult = K_sed
        self.grid._veg_K_br_mult = K_br
        self.grid._veg_D_mult = D

        if "water__unit_flux_in" in self.grid.at_node:
            # Write in-place (not a reassignment) so any component holding a
            # reference to this field array sees the update, matching how
            # PrecipitationComponent sets the runoff base.
            self.grid.at_node["water__unit_flux_in"][:] = self.grid._base_runoff * runoff

    def run(self, dt):
        self.current_timestep += 1
        self._elapsed_time += dt

        # On the first step, re-apply multipliers unconditionally so that
        # water__unit_flux_in — which FlowAccumulator adds after this component
        # is constructed — receives the correct runoff scaling in both modes.
        if self.current_timestep == 1:
            self._update_multipliers()

        if self.mode == 'Transition':
            changed = False
            for i, t in enumerate(self.transitions):
                if i in self._applied_transitions:
                    continue
                if self._elapsed_time >= t['year']:
                    src = t['source_class_id']
                    tgt = t['target_class_id']
                    mask = self.grid._veg_class_grid == src
                    if mask.any():
                        self.grid._veg_class_grid[mask] = tgt
                        changed = True
                    self._applied_transitions.add(i)
            if changed:
                self._update_multipliers()

        # Re-apply the runoff multiplier every step so it composes with a
        # (possibly time-varying) precipitation base set just before this runs.
        if "water__unit_flux_in" in self.grid.at_node:
            self._update_multipliers()


# =========================================================
# LITHOLOGY
# =========================================================

class LithoLayersComponent(SimulationComponent):
    """
    Wraps Landlab's LithoLayers with MaterialLayers mode.

    z0s  — cumulative positive depths (m) from surface to the bottom of each
            layer, ordered surface-to-base.  E.g. [10, 30] means the top layer
            occupies 0-10 m and the second layer occupies 10-30 m.
    ids  — rock-type ID for each layer (same order as z0s).
    attrs — {'K_sp': {id: value, ...}}  (and optionally other properties).

    After each run_one_step() the K_sp field on the grid is refreshed so
    SpaceComponent always reads the currently exposed rock's erodibility.
    """

    def __init__(self, grid, **params):
        super().__init__(grid)

        def safe(v):
            if isinstance(v, str):
                return ast.literal_eval(v)
            return v

        z0s  = list(safe(params["z0s"]))
        ids  = list(safe(params["ids"]))
        attrs = safe(params["attrs"])

        x0 = float(params.get("x0", 0.0))
        y0 = float(params.get("y0", 0.0))

        # LithoLayers automatically creates and maintains grid.at_node["K_sp"]
        # IN-PLACE.  We must not reassign that field anywhere, or downstream
        # components holding a reference to it would go stale.
        self.lith = LithoLayers(
            grid, z0s, ids, attrs,
            x0=x0, y0=y0,
            layer_type="MaterialLayers",
            rock_id=ids[-1],   # deposited material uses the base rock type
        )

    def run(self, dt):
        # Updates grid.at_node["K_sp"] in-place to the currently exposed rock.
        self.lith.run_one_step()


# =========================================================
# SPACE
# =========================================================

class SpaceComponent(BaseSpaceComponent):
    """Landlab ``Space`` (Shobe et al. 2017)."""

    eroder_class = Space


# =========================================================
# SPACE LARGE SCALE
# =========================================================

class SpaceLargeScaleEroderComponent(BaseSpaceComponent):
    """Landlab ``SpaceLargeScaleEroder`` (its inner loop is replaced by the
    corrected version in space_fix.py when numba is installed)."""

    eroder_class = SpaceLargeScaleEroder


# =========================================================
# FLOW (FIXED)
# =========================================================

class FlowAccumulatorComponent(SimulationComponent):
    """Routes flow and handles depressions each step.

    Depression handling: FlowDirectorSteepest/D8 alone dead-ends flow in
    internal pits, so SPACE dumps the whole upstream sediment load into the
    sink -- the runaway multi-thousand-metre "deposition" spike. LakeMapperBarnes
    (Barnes priority-flood, pure-landlab/Cython -- no extra native
    dependency) reroutes flow across depressions each step in near-linear
    time.

    Its depression rerouting (``reaccumulate_flow=True``) calls into
    Landlab's Braun & Willett stack-building algorithm
    (``flow_accum_bw.add_to_stack``), which is a Cython function that
    recurses once per donor node with no depth guard -- deliberately
    bypassing Python's own recursion limit (see the comment in landlab's
    ``flow_accum_bw.py``). For a large/complex drainage network the
    recursion depth can exceed the OS thread's native stack, causing an
    uncatchable crash (`Windows fatal exception: access violation` /
    segfault) that takes the whole process down with no traceback -- this is
    what happened on the ~9.4M-cell production grid. Landlab's
    ``PriorityFloodFlowRouter`` avoids this recursion entirely, but it
    requires the ``richdem`` package, which has no reliable prebuilt wheel on
    either Windows or macOS and was a bigger installation burden than the
    crash it prevents. Mitigated instead by giving the simulation's
    background thread a much larger native stack (see
    ``SimulationWorker.setStackSize`` in ``app/ui/workers.py``), which raises
    the recursion depth this can tolerate without the extra dependency.
    """

    def __init__(self, grid, **params):
        super().__init__(grid)

        # FlowAccumulator hands unknown keyword arguments on to Landlab
        # (which rejects them), so drop keys that belong to other components.
        for bad in ["erodibility_map", "lithology_type", "geology_file"]:
            params.pop(bad, None)

        if "water__unit_flux_in" not in grid.at_node:
            grid.add_ones("water__unit_flux_in", at="node")

        _director = str(params.get("flow_director", "")).upper()
        if "MFD" in _director or "DINF" in _director:
            # Landlab's SPACE erosion components and LakeMapperBarnes refuse
            # route-to-multiple grids; fail clearly instead of deep in Landlab.
            raise ValueError(
                f"Flow routing '{params.get('flow_director')}' sends water to several "
                "neighbours at once, which the erosion processes can't use. "
                "Use FlowDirectorD8 or FlowDirectorSteepest.")

        self.flow = FlowAccumulator(grid, **params)

        # Crucially it fills a SCRATCH surface (`_depression_fill__surface`), not
        # `topographic__elevation`, so the rerouting never injects fake sediment
        # into the terrain that SPACE erodes.
        if "_depression_fill__surface" not in grid.at_node:
            grid.add_zeros("_depression_fill__surface", at="node")

        director = str(params.get("flow_director", "")).lower()
        method = "D8" if "d8" in director else "Steepest"
        self.lake_mapper = LakeMapperBarnes(
            grid,
            method=method,
            surface="topographic__elevation",
            fill_surface="_depression_fill__surface",
            fill_flat=False,
            redirect_flow_steepest_descent=True,
            reaccumulate_flow=True,
            # A pit can "overfill" when applying the minimum gradient would spill
            # it through two outlets at once; tolerate it rather than aborting.
            ignore_overfill=True,
        )

    def run(self, dt):
        self.flow.run_one_step()
        self.lake_mapper.run_one_step()


# =========================================================
# DIFFUSER
# =========================================================

class DepthDependentDiffuserComponent(SimulationComponent):

    def __init__(self, grid, **params):
        super().__init__(grid)

        if "soil__depth" not in grid.at_node:
            grid.add_ones("soil__depth", at="node")

        if "soil_production__rate" not in grid.at_node:
            grid.add_zeros("soil_production__rate", at="node")

        if "bedrock__elevation" not in grid.at_node:
            grid.add_field(
                "bedrock__elevation",
                grid.at_node["topographic__elevation"].copy() - grid.at_node["soil__depth"].copy(),
                at="node",
            )

        self._base_kd = float(params.get("linear_diffusivity", 1.0))

        # Filter to the landlab eroder's accepted args (same guard the SPACE
        # wrappers use), so an extra non-landlab config key never raises.
        valid = inspect.signature(DepthDependentDiffuser.__init__).parameters
        safe_params = {k: v for k, v in params.items() if k in valid}
        self.diff = DepthDependentDiffuser(grid, **safe_params)

    def run(self, dt):
        # DepthDependentDiffuser stores its diffusivity as a scalar in `_K`
        # (used per-link in soilflux). Vegetation cover reduces hillslope
        # transport; since _K is scalar we apply the mean cover multiplier.
        if hasattr(self.grid, '_veg_D_mult'):
            mean_mult = float(np.mean(self.grid._veg_D_mult))
            self.diff._K = self._base_kd * mean_mult
        else:
            self.diff._K = self._base_kd

        # DepthDependentDiffuser.soilflux() is a plain explicit forward-Euler
        # update (elevation += dhdt * dt) with no stability check of its own.
        # Explicit diffusion is only stable when dt <= dx^2 / (4*D). Here the
        # flux is K * H* * (1 - exp(-H/H*)) * slope, so the largest effective
        # diffusivity is D = K * H* (the decay depth), not K alone. At fine
        # grid resolutions (e.g. sub-metre LiDAR DEMs) a user-chosen dt of
        # years-to-decades can be many times over that limit, which makes the
        # elevation field oscillate and diverge -- this in turn produces an
        # increasingly pathological, pit-riddled drainage network each step
        # (and can destabilize downstream flow-routing/erosion components
        # too). Substepping internally keeps this component numerically
        # stable regardless of what dt or grid resolution the user picks, so
        # nothing else needs to change.
        D_eff = float(self.diff._K) * float(self.diff._soil_transport_decay_depth)
        if D_eff > 0:
            cell_size = min(float(self.grid.dx), float(self.grid.dy))
            dt_max = (cell_size ** 2) / (4.0 * D_eff)
            n_substeps = max(1, int(np.ceil(dt / dt_max)))
            if n_substeps > 10000:
                logger.warning(f"DepthDependentDiffuserComponent: stability would require "
                               f"{n_substeps} substeps for dt={dt}; capping at 10000 "
                               "(diffusivity may be unrealistically high for this grid resolution).")
                n_substeps = 10000
        else:
            n_substeps = 1

        sub_dt = dt / n_substeps
        for _ in range(n_substeps):
            self.diff.run_one_step(sub_dt)