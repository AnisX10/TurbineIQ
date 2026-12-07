"""Off-design operation and simplified load control of the calibrated 6B.03 model.

Off-design physics comes from TESPy: the compressor follows a characteristic
map in corrected speed and flow with an inlet-guide-vane (IGV) correction, and
the turbine follows Stodola's cone law with an efficiency characteristic. The
shaft runs at constant mechanical speed, so ambient temperature changes the
compressor's corrected speed.

The control logic is a simplified, generic single-shaft scheme, not GE control
software and not Mark VIe logic:

1. Base load: firing temperature held at its limit, IGVs fully open.
2. Part load, first stage: close the IGVs while holding exhaust temperature at
   its base-load value for that ambient (keeps exhaust heat high).
3. Part load, second stage: with IGVs at their closure limit, reduce firing
   temperature to meet the demand.

The IGV closure limit and the use of the base-load exhaust temperature as the
part-load set point are stated assumptions, not OEM values.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from scipy.optimize import brentq
from tespy.tools.characteristics import CharLine, CharMap

from .ge6b03 import (
    CalibrationResult,
    Ge6b03GasPath,
    ModelAssumptions,
    OperatingPoint,
    calibrate_to_catalog,
    pressure_ratio_map,
    smooth_efficiency_map,
)

BASE_LOAD = "base_load"
IGV_CONTROL = "igv_exhaust_temperature_control"
FIRING_REDUCTION = "firing_temperature_reduction"


@dataclass(frozen=True)
class ControlLimits:
    """Generic control limits; assumptions, not OEM settings."""

    firing_temperature_limit_c: float
    max_igv_closure_deg: float = 28.0
    minimum_firing_temperature_c: float = 850.0
    # Exhaust temperature held while the IGVs close at part load. None holds
    # the base-load exhaust temperature for that ambient (the generic logic).
    # Many units hold a fixed, higher "isotherm" instead; set it from the
    # site's control settings (see twin/site.py).
    part_load_exhaust_c: float | None = None


@dataclass(frozen=True)
class HealthState:
    """Component health as fractional changes from the new-and-clean machine.

    ``compressor_flow_delta=-0.03`` means the compressor passes 3 % less
    corrected flow at the same corrected speed (fouling). Efficiency deltas
    scale the isentropic efficiency (``-0.02`` = 2 % lower). The inlet loss is
    the inlet filter pressure drop in mbar.
    """

    compressor_flow_delta: float = 0.0
    compressor_efficiency_delta: float = 0.0
    turbine_efficiency_delta: float = 0.0
    inlet_pressure_loss_mbar: float = 0.0

    def __post_init__(self) -> None:
        for name in (
            "compressor_flow_delta",
            "compressor_efficiency_delta",
            "turbine_efficiency_delta",
        ):
            if not -0.3 < getattr(self, name) < 0.1:
                raise ValueError(f"{name} is outside the supported range (-0.3, 0.1)")
        if not 0 <= self.inlet_pressure_loss_mbar < 100:
            raise ValueError("inlet_pressure_loss_mbar must be in [0, 100)")


NEW_AND_CLEAN = HealthState()


@dataclass(frozen=True)
class OffDesignPoint:
    point: OperatingPoint
    igv_closure_deg: float
    pressure_ratio: float
    compressor_isentropic_efficiency: float
    turbine_isentropic_efficiency: float
    mode: str
    demand_met: bool = True

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["point"] = self.point.to_dict()
        return payload


class Ge6b03OffDesign:
    """Solve off-design states around the calibrated design point."""

    def __init__(
        self,
        calibration: CalibrationResult | None = None,
        assumptions: ModelAssumptions | None = None,
    ) -> None:
        self.calibration = calibration or calibrate_to_catalog(assumptions=assumptions)
        self._gas_path = Ge6b03GasPath(assumptions)
        self._gas_path.solve(self.calibration.parameters)
        self._design_state = self._gas_path.design_state()
        self.limits = ControlLimits(
            firing_temperature_limit_c=self.calibration.parameters.firing_temperature_c
        )
        self._warm = False
        self._turbine_char = self._gas_path.turbine.eta_s_char.char_func
        self.health = NEW_AND_CLEAN

    def apply_health(self, health: HealthState) -> None:
        """Degrade (or restore) the component characteristics used off-design."""

        k = self._gas_path.assumptions.speed_flow_sensitivity
        pr_map = pressure_ratio_map(k)
        eta_map = smooth_efficiency_map(speed_flow_sensitivity=k)
        flow = 1.0 + health.compressor_flow_delta
        self._gas_path.compressor.set_attr(
            char_map_pr=CharMap(x=pr_map.x, y=pr_map.y * flow, z=pr_map.z),
            char_map_eta_s=CharMap(
                x=eta_map.x,
                y=eta_map.y * flow,
                z=eta_map.z * (1.0 + health.compressor_efficiency_delta),
            ),
        )
        line = self._turbine_char
        self._gas_path.turbine.set_attr(
            eta_s_char=CharLine(x=line.x, y=line.y * (1.0 + health.turbine_efficiency_delta))
        )
        self.health = health

    # -- raw off-design solve -------------------------------------------------

    def solve(
        self,
        ambient_temperature_c: float,
        ambient_pressure_bar: float = 1.01325,
        *,
        igv_closure_deg: float | None = 0.0,
        firing_temperature_c: float | None = None,
        net_output_mw: float | None = None,
        exhaust_temperature_c: float | None = None,
        mode: str = "custom",
    ) -> OffDesignPoint:
        """Solve one off-design point.

        Give exactly two of: ``igv_closure_deg``, ``firing_temperature_c``,
        ``net_output_mw``, ``exhaust_temperature_c`` (``igv_closure_deg=None``
        lets the IGV angle float).
        """

        given = [
            igv_closure_deg is not None,
            firing_temperature_c is not None,
            net_output_mw is not None,
            exhaust_temperature_c is not None,
        ]
        if sum(given) != 2:
            raise ValueError("specify exactly two of IGV, firing T, net output, exhaust T")
        if ambient_pressure_bar <= 0:
            raise ValueError("ambient_pressure_bar must be greater than zero")
        if net_output_mw is not None and net_output_mw <= 0:
            raise ValueError("net_output_mw must be greater than zero")

        gp = self._gas_path
        inlet_pressure = ambient_pressure_bar - self.health.inlet_pressure_loss_mbar / 1000.0
        gp.c_inlet.set_attr(T=ambient_temperature_c, p=inlet_pressure)
        # The stack discharges to ambient even when the inlet filter loses pressure.
        gp.c_exhaust.set_attr(p=ambient_pressure_bar)
        requested = (igv_closure_deg, firing_temperature_c, net_output_mw, exhaust_temperature_c)
        self._set_specs(*requested)
        converged = self._run()
        if not converged and self._warm:
            # A warm start from a distant previous state can fall into a
            # non-physical root; retry from the design state.
            self._warm = False
            converged = self._run()
        if not converged and (net_output_mw is not None or exhaust_temperature_c is not None):
            # Output or exhaust-temperature specs are harder to start cold (and
            # the Newton path depends on TESPy's internal variable order). Anchor
            # on a firing-temperature solve first, then switch specs warm.
            anchor_igv = 0.0 if igv_closure_deg is None else igv_closure_deg
            self._set_specs(anchor_igv, self.limits.firing_temperature_limit_c, None, None)
            if self._run():
                self._warm = True
                self._set_specs(*requested)
                converged = self._run()
        if not converged:
            self._warm = False
            self._set_specs(*requested)
            converged = self._run(robust=True)
        if not converged:
            self._warm = False
            raise RuntimeError(f"off-design solve did not converge (status {gp.network.status})")
        self._warm = True
        point = gp._operating_point()
        return OffDesignPoint(
            point=point,
            igv_closure_deg=float(gp.compressor.igva.val),
            pressure_ratio=point.compressor_discharge_pressure_bar / inlet_pressure,
            compressor_isentropic_efficiency=float(gp.compressor.eta_s.val),
            turbine_isentropic_efficiency=float(gp.turbine.eta_s.val),
            mode=mode,
        )

    def _set_specs(
        self,
        igv_closure_deg: float | None,
        firing_temperature_c: float | None,
        net_output_mw: float | None,
        exhaust_temperature_c: float | None,
    ) -> None:
        gp = self._gas_path
        gp.compressor.set_attr(igva="var" if igv_closure_deg is None else igv_closure_deg)
        gp.c_firing.set_attr(T=firing_temperature_c)
        gp.e_grid.set_attr(E=net_output_mw)
        gp.c_exhaust.set_attr(T=exhaust_temperature_c)

    def _run(self, *, robust: bool = False) -> bool:
        """One TESPy off-design solve; True only for a clean convergence.

        A cold solve starts from the design state explicitly, so values left
        behind by a failed solve are not reused.
        """

        network = self._gas_path.network
        try:
            network.solve(
                "offdesign",
                design_path=self._design_state,
                init_path=None if self._warm else self._design_state,
                init_previous=self._warm,
                block_solve_fluid_composition=False,
                robust_relax=robust,
            )
        except ValueError:
            # A diverging Newton step can push CoolProp outside its valid
            # range (for example hundreds of bar); treat it as a failed solve.
            network.status = 99
            return False
        if network.status == 2 and _stalled_at_tolerance(network):
            # The compressor map is piecewise linear, so Newton can stall on a
            # kink with residuals already negligible. Accept that iterate.
            network._postprocess()
            network.status = 0
        # Status 1 means TESPy converged but a component left its valid range
        # (for example lambda < 1 in the combustor): a non-physical root.
        return network.status == 0

    # -- simplified control ---------------------------------------------------

    def base_load(
        self, ambient_temperature_c: float, ambient_pressure_bar: float = 1.01325
    ) -> OffDesignPoint:
        return self.solve(
            ambient_temperature_c,
            ambient_pressure_bar,
            igv_closure_deg=0.0,
            firing_temperature_c=self.limits.firing_temperature_limit_c,
            mode=BASE_LOAD,
        )

    def dispatch(
        self,
        demand_mw: float,
        ambient_temperature_c: float,
        ambient_pressure_bar: float = 1.01325,
    ) -> OffDesignPoint:
        """Meet a load demand with the simplified IGV-then-firing-temperature logic."""

        if demand_mw <= 0:
            raise ValueError("demand_mw must be greater than zero")
        base = self.base_load(ambient_temperature_c, ambient_pressure_bar)
        if demand_mw >= base.point.net_output_mw:
            met = demand_mw <= base.point.net_output_mw * (1 + 1e-6)
            return OffDesignPoint(**{**base.__dict__, "demand_met": met})

        try:
            igv = self.solve(
                ambient_temperature_c,
                ambient_pressure_bar,
                igv_closure_deg=None,
                net_output_mw=demand_mw,
                exhaust_temperature_c=(
                    base.point.exhaust_temperature_c
                    if self.limits.part_load_exhaust_c is None
                    else self.limits.part_load_exhaust_c
                ),
                mode=IGV_CONTROL,
            )
        except RuntimeError:
            # Below the IGV range the floating-IGV problem may have no solution.
            igv = None
        if igv is not None and 0.0 <= igv.igv_closure_deg <= self.limits.max_igv_closure_deg:
            return igv
        # Second stage: IGVs at their limit, firing temperature reduced. Solving
        # with firing temperature as the input and searching it is more robust
        # than asking TESPy to float firing temperature directly.
        closure = self.limits.max_igv_closure_deg
        upper = self.limits.firing_temperature_limit_c
        lower = self.limits.minimum_firing_temperature_c

        def shortfall(firing_c: float) -> float:
            return (
                self.solve(
                    ambient_temperature_c,
                    ambient_pressure_bar,
                    igv_closure_deg=closure,
                    firing_temperature_c=firing_c,
                    mode=FIRING_REDUCTION,
                ).point.net_output_mw
                - demand_mw
            )

        # March down in small steps so every solve starts close to the last
        # converged state, then refine inside the bracket.
        previous = upper
        bracket = None
        firing_c = upper
        while firing_c > lower + 1e-9:
            firing_c = max(firing_c - FIRING_STEP_C, lower)
            try:
                gap = shortfall(firing_c)
            except RuntimeError:
                break
            if gap <= 0:
                bracket = (firing_c, previous)
                break
            previous = firing_c
        if bracket is None:
            raise ValueError(
                f"demand {demand_mw:.1f} MW is below the modelled turndown "
                f"(firing temperature floor {lower:.0f} C or solver limit near "
                f"{previous:.0f} C)"
            )
        firing = brentq(shortfall, bracket[0], bracket[1], xtol=0.01)
        return self.solve(
            ambient_temperature_c,
            ambient_pressure_bar,
            igv_closure_deg=closure,
            firing_temperature_c=firing,
            mode=FIRING_REDUCTION,
        )


# Largest scaled equation residual accepted when TESPy stops making progress.
STALL_TOLERANCE = 1e-4
# Step used when marching firing temperature down at deep part load.
FIRING_STEP_C = 25.0


def _stalled_at_tolerance(network) -> bool:
    """True if a stalled TESPy solve is already converged in practice.

    Uses TESPy internals (pinned to <0.13): the scaled residual vector of the
    last Newton iterate.
    """

    problem = getattr(network, "_problem", None)
    if problem is None or getattr(problem, "residual", None) is None:
        return False
    try:
        scaled = problem.scaled_residual()
    except Exception:  # noqa: BLE001 - internals may change; fail closed
        return False
    return bool(len(scaled)) and float(max(abs(value) for value in scaled)) < STALL_TOLERANCE
