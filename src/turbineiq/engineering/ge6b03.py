"""TESPy gas-path model of a GE 6B.03-class single-shaft gas turbine.

The network uses real-gas mixture properties (CoolProp via TESPy) and a
stoichiometric combustion chamber, replacing the constant-cp assumptions of
``engineering.core`` for twin work. Its design point is calibrated to the
public GE Vernova catalog rating. The fitted firing temperature, turbine
efficiency and lumped drivetrain efficiency are *effective* values that absorb
what the model does not represent (cooling-air flows, seal leakage,
inlet/exhaust losses, gearbox, generator, auxiliaries). They are not OEM data
and must not be used as operating limits.

Why four calibrated unknowns and one fixed assumption: given net output,
efficiency and exhaust mass flow, the first law fixes the exhaust enthalpy, so
the catalog exhaust temperature only closes if the unmodelled losses are
accounted for. That is the job of the lumped drivetrain efficiency. Compressor
efficiency, firing temperature and turbine efficiency then form a one-parameter
family that the catalog alone cannot separate; a compressor discharge
temperature measurement would. Until such data exist, compressor efficiency is
a stated assumption.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace

import numpy as np
from scipy.optimize import least_squares
from tespy.components import (
    DiabaticCombustionChamber,
    Generator,
    PowerBus,
    PowerSink,
    Sink,
    Source,
    Turbine,
    TurboCompressor,
)
from tespy.connections import Connection, PowerConnection, Ref
from tespy.networks import Network
from tespy.tools.characteristics import CharMap

CATALOG_SOURCE = (
    "GE Vernova 2025 Gas Power catalog (GEA35241), 6B.03 simple-cycle and "
    "heavy-duty parameter tables; ISO conditions, natural gas, net plant rating."
)

# Dry air by mass fraction; humidity is not modelled in Phase 1.
DRY_AIR = {"Ar": 0.0129, "N2": 0.7553, "CO2": 0.0004, "O2": 0.2314}
# Natural gas approximated as pure methane.
METHANE_FUEL = {"CH4": 1.0, "CO2": 0.0, "H2": 0.0}

# Compressor map grid (corrected speed lines x, non-dimensional flow y) from the
# TESPy default map (Plis et al. 2016), which TESPy also uses for pressure ratio.
_MAP_SPEED = np.array([0.81, 0.87, 0.946, 0.971, 1.0, 1.029, 1.062])
_MAP_FLOW = np.array(
    [
        [0.46, 0.481, 0.502, 0.523, 0.543, 0.562, 0.583, 0.598, 0.606, 0.612],
        [0.59, 0.605, 0.62, 0.64, 0.66, 0.685, 0.703, 0.71, 0.711, 0.713],
        [0.767, 0.805, 0.838, 0.859, 0.87, 0.876, 0.878, 0.878, 0.879, 0.88],
        [0.874, 0.908, 0.93, 0.943, 0.953, 0.961, 0.962, 0.963, 0.963, 0.964],
        [0.948, 0.974, 0.987, 0.995, 1.0, 1.002, 1.005, 1.005, 1.006, 1.006],
        [1.014, 1.017, 1.02, 1.023, 1.026, 1.028, 1.03, 1.032, 1.034, 1.036],
        [1.045, 1.047, 1.049, 1.051, 1.052, 1.053, 1.054, 1.054, 1.055, 1.056],
    ]
)


# Pressure ratio relative to design on the same grid (TESPy default / Plis 2016).
_MAP_PR = np.array(
    [
        [0.502, 0.493, 0.485, 0.467, 0.442, 0.411, 0.378, 0.344, 0.31, 0.276],
        [0.65, 0.637, 0.617, 0.589, 0.556, 0.519, 0.482, 0.445, 0.407, 0.37],
        [0.931, 0.917, 0.893, 0.859, 0.82, 0.779, 0.738, 0.698, 0.657, 0.616],
        [1.05, 1.02, 0.982, 0.939, 0.895, 0.851, 0.806, 0.762, 0.717, 0.672],
        [1.195, 1.151, 1.102, 1.052, 1.0, 0.951, 0.9, 0.85, 0.799, 0.748],
        [1.34, 1.276, 1.213, 1.149, 1.085, 1.022, 0.958, 0.894, 0.831, 0.767],
        [1.441, 1.37, 1.3, 1.229, 1.158, 1.088, 1.017, 0.946, 0.876, 0.805],
    ]
)

# Fitted so that base-load exhaust flow vs compressor inlet temperature follows
# GE's published single-shaft heavy-duty curve (GER-3567H, Figure 9). With the
# unscaled Plis map, corrected flow reacted about 1.7x too strongly to
# corrected speed, so mass flow and output fell too fast on hot days.
DEFAULT_SPEED_FLOW_SENSITIVITY = 0.55


def _scaled_flow(speed_flow_sensitivity: float) -> np.ndarray:
    if not 0 < speed_flow_sensitivity <= 1.5:
        raise ValueError("speed_flow_sensitivity must be in (0, 1.5]")
    return 1.0 + speed_flow_sensitivity * (_MAP_FLOW - 1.0)


def pressure_ratio_map(
    speed_flow_sensitivity: float = DEFAULT_SPEED_FLOW_SENSITIVITY,
) -> CharMap:
    """Plis pressure-ratio map with flow deviations scaled by ``speed_flow_sensitivity``."""

    return CharMap(x=_MAP_SPEED, y=_scaled_flow(speed_flow_sensitivity), z=_MAP_PR)


def smooth_efficiency_map(
    flow_curvature: float = 0.8,
    speed_curvature: float = 0.25,
    speed_flow_sensitivity: float = DEFAULT_SPEED_FLOW_SENSITIVITY,
) -> CharMap:
    """Generic efficiency map: a smooth bowl peaking at the design point.

    The TESPy default efficiency map puts the design point on a steep flank, so
    efficiency collapses from 0.86 to about 0.80 at cold ambient (corrected
    speed above 1). That made cold-day power flatten, opposite to both the
    UCI 551 data and GE's published curve. This replacement is an explicit
    generic assumption, not a measured 6B.03 map:
    eta/eta_design = 1 - a (flow - 1)^2 - b (speed - 1)^2.
    """

    flow = _scaled_flow(speed_flow_sensitivity)
    ratio = (
        1.0
        - flow_curvature * (flow - 1.0) ** 2
        - speed_curvature * (_MAP_SPEED[:, None] - 1.0) ** 2
    )
    return CharMap(x=_MAP_SPEED, y=flow, z=ratio)


@dataclass(frozen=True)
class CatalogRating:
    """Published ISO rating used as the calibration target."""

    net_output_mw: float = 45.0
    net_efficiency_lhv: float = 0.334
    pressure_ratio: float = 12.8
    exhaust_temperature_c: float = 561.0
    exhaust_mass_flow_kg_s: float = 145.1
    ambient_temperature_c: float = 15.0
    ambient_pressure_bar: float = 1.01325
    source: str = CATALOG_SOURCE


GE_6B03_CATALOG = CatalogRating()


@dataclass(frozen=True)
class ModelAssumptions:
    """Fixed modelling assumptions that are *not* calibrated."""

    compressor_isentropic_efficiency: float = 0.86
    speed_flow_sensitivity: float = DEFAULT_SPEED_FLOW_SENSITIVITY
    combustor_pressure_ratio: float = 0.97
    combustor_heat_efficiency: float = 0.99
    fuel_temperature_c: float = 25.0
    fuel_to_compressor_pressure_ratio: float = 1.3

    def notes(self) -> tuple[str, ...]:
        return (
            "Dry air; ambient humidity is not modelled.",
            "Fuel is pure methane; real natural-gas composition is not modelled.",
            "No explicit cooling-air, leakage, inlet or exhaust losses: fitted "
            "efficiencies and firing temperature are effective values.",
            f"Compressor isentropic efficiency fixed at "
            f"{self.compressor_isentropic_efficiency}: the catalog cannot separate it "
            "from firing temperature and turbine efficiency.",
            "Gearbox, generator, auxiliary and other unmodelled losses are lumped "
            "into one calibrated drivetrain efficiency.",
            f"Combustor pressure ratio {self.combustor_pressure_ratio}, heat-loss "
            f"efficiency {self.combustor_heat_efficiency}.",
            "Auxiliary loads are not separated from net output.",
        )


@dataclass(frozen=True)
class GasPathParameters:
    """Inputs that define one design-mode operating point."""

    air_mass_flow_kg_s: float
    firing_temperature_c: float
    compressor_isentropic_efficiency: float
    turbine_isentropic_efficiency: float
    drivetrain_efficiency: float = 0.985
    pressure_ratio: float = GE_6B03_CATALOG.pressure_ratio
    ambient_temperature_c: float = GE_6B03_CATALOG.ambient_temperature_c
    ambient_pressure_bar: float = GE_6B03_CATALOG.ambient_pressure_bar


@dataclass(frozen=True)
class OperatingPoint:
    """Solved gas-path state, in SI-style engineering units."""

    net_output_mw: float
    net_efficiency_lhv: float
    heat_rate_kj_per_kwh: float
    fuel_thermal_input_mw: float
    compressor_power_mw: float
    turbine_power_mw: float
    air_mass_flow_kg_s: float
    fuel_mass_flow_kg_s: float
    exhaust_mass_flow_kg_s: float
    compressor_inlet_temperature_c: float
    compressor_discharge_temperature_c: float
    compressor_discharge_pressure_bar: float
    firing_temperature_c: float
    exhaust_temperature_c: float
    air_to_stoichiometric_ratio: float

    def to_dict(self) -> dict[str, float]:
        return asdict(self)


class Ge6b03GasPath:
    """A reusable TESPy network for the single-shaft open cycle."""

    def __init__(self, assumptions: ModelAssumptions | None = None) -> None:
        self.assumptions = assumptions or ModelAssumptions()
        self._build()
        self._solved_once = False

    def _build(self) -> None:
        a = self.assumptions
        nw = Network()
        nw.units.set_defaults(temperature="degC", pressure="bar", heat="MW", power="MW")
        nw.iterinfo = False

        self.compressor = TurboCompressor("compressor")
        self.combustor = DiabaticCombustionChamber("combustor")
        self.turbine = Turbine("turbine")
        air = Source("ambient air")
        fuel = Source("fuel gas")
        exhaust = Sink("exhaust stack")

        self.c_inlet = Connection(air, "out1", self.compressor, "in1", label="1")
        self.c_cdp = Connection(self.compressor, "out1", self.combustor, "in1", label="2")
        self.c_firing = Connection(self.combustor, "out1", self.turbine, "in1", label="3")
        self.c_exhaust = Connection(self.turbine, "out1", exhaust, "in1", label="4")
        self.c_fuel = Connection(fuel, "out1", self.combustor, "in2", label="5")
        nw.add_conns(self.c_inlet, self.c_cdp, self.c_firing, self.c_exhaust, self.c_fuel)

        self.generator = Generator("generator")
        grid = PowerSink("grid")
        shaft = PowerBus("shaft", num_in=1, num_out=2)
        self.e_turbine = PowerConnection(self.turbine, "power", shaft, "power_in1", label="e1")
        self.e_compressor = PowerConnection(
            shaft, "power_out1", self.compressor, "power", label="e2"
        )
        e_gen_in = PowerConnection(shaft, "power_out2", self.generator, "power_in", label="e3")
        self.e_grid = PowerConnection(self.generator, "power_out", grid, "power", label="e4")
        nw.add_conns(self.e_turbine, self.e_compressor, e_gen_in, self.e_grid)

        self.combustor.set_attr(pr=a.combustor_pressure_ratio, eta=a.combustor_heat_efficiency)
        self.c_inlet.set_attr(fluid=DRY_AIR, design=["m"])
        # Design mode: pressure ratio and efficiencies are inputs. Off-design: the
        # compressor follows its map (with IGV) and the turbine its cone law.
        self.compressor.set_attr(
            design=["pr", "eta_s"],
            offdesign=["char_map_pr", "char_map_eta_s"],
            char_map_pr=pressure_ratio_map(a.speed_flow_sensitivity),
            char_map_eta_s=smooth_efficiency_map(
                speed_flow_sensitivity=a.speed_flow_sensitivity
            ),
        )
        self.turbine.set_attr(design=["eta_s"], offdesign=["eta_s_char", "cone"])
        self.c_fuel.set_attr(T=a.fuel_temperature_c, fluid=METHANE_FUEL)
        self.c_fuel.set_attr(p=Ref(self.c_cdp, a.fuel_to_compressor_pressure_ratio, 0))
        self.c_exhaust.set_attr(p=Ref(self.c_inlet, 1, 0))
        self.network = nw

    def solve(self, params: GasPathParameters) -> OperatingPoint:
        """Solve one operating point; raises RuntimeError if TESPy does not converge."""

        _validate(params)
        self.c_inlet.set_attr(
            p=params.ambient_pressure_bar,
            T=params.ambient_temperature_c,
            m=params.air_mass_flow_kg_s,
        )
        self.c_firing.set_attr(T=params.firing_temperature_c)
        self.e_grid.set_attr(E=None)
        self.c_exhaust.set_attr(T=None)
        self.compressor.set_attr(igva=None)
        self.compressor.set_attr(
            pr=params.pressure_ratio, eta_s=params.compressor_isentropic_efficiency
        )
        self.turbine.set_attr(eta_s=params.turbine_isentropic_efficiency)
        self.generator.set_attr(eta=params.drivetrain_efficiency)

        self.network.solve(
            "design",
            init_previous=self._solved_once,
            block_solve_fluid_composition=False,
        )
        if not self.network.status == 0:
            self._solved_once = False
            raise RuntimeError(f"TESPy did not converge (status {self.network.status})")
        self._solved_once = True
        return self._operating_point()

    def design_state(self) -> dict:
        """Return the last solved design state for use as an off-design reference."""

        if not self._solved_once:
            raise RuntimeError("solve a design point before exporting its state")
        return self.network.save(as_dict=True)

    def _operating_point(self) -> OperatingPoint:
        net = float(self.e_grid.E.val)
        thermal_input = float(self.combustor.ti.val)
        return OperatingPoint(
            net_output_mw=net,
            net_efficiency_lhv=net / thermal_input,
            heat_rate_kj_per_kwh=thermal_input / net * 3600.0,
            fuel_thermal_input_mw=thermal_input,
            compressor_power_mw=float(self.e_compressor.E.val),
            turbine_power_mw=float(self.e_turbine.E.val),
            air_mass_flow_kg_s=float(self.c_inlet.m.val),
            fuel_mass_flow_kg_s=float(self.c_fuel.m.val),
            exhaust_mass_flow_kg_s=float(self.c_exhaust.m.val),
            compressor_inlet_temperature_c=float(self.c_inlet.T.val),
            compressor_discharge_temperature_c=float(self.c_cdp.T.val),
            compressor_discharge_pressure_bar=float(self.c_cdp.p.val),
            firing_temperature_c=float(self.c_firing.T.val),
            exhaust_temperature_c=float(self.c_exhaust.T.val),
            air_to_stoichiometric_ratio=float(self.combustor.lamb.val),
        )


@dataclass(frozen=True)
class CalibrationResult:
    parameters: GasPathParameters
    point: OperatingPoint
    target: CatalogRating
    relative_errors: dict[str, float]
    function_evaluations: int
    assumptions: tuple[str, ...]

    @property
    def max_abs_relative_error(self) -> float:
        return max(abs(value) for value in self.relative_errors.values())

    def to_dict(self) -> dict[str, object]:
        return {
            "parameters": asdict(self.parameters),
            "point": self.point.to_dict(),
            "target": asdict(self.target),
            "relative_errors": dict(self.relative_errors),
            "max_abs_relative_error": self.max_abs_relative_error,
            "function_evaluations": self.function_evaluations,
            "assumptions": list(self.assumptions),
        }


def relative_errors(point: OperatingPoint, target: CatalogRating) -> dict[str, float]:
    return {
        "net_output": point.net_output_mw / target.net_output_mw - 1.0,
        "net_efficiency": point.net_efficiency_lhv / target.net_efficiency_lhv - 1.0,
        "exhaust_temperature": (point.exhaust_temperature_c - target.exhaust_temperature_c)
        / target.exhaust_temperature_c,
        "exhaust_mass_flow": point.exhaust_mass_flow_kg_s / target.exhaust_mass_flow_kg_s - 1.0,
    }


def calibrate_to_catalog(
    target: CatalogRating = GE_6B03_CATALOG,
    *,
    assumptions: ModelAssumptions | None = None,
    model: Ge6b03GasPath | None = None,
) -> CalibrationResult:
    """Fit air flow, firing temperature, turbine and drivetrain efficiency.

    Four unknowns are matched to four published values (net output, net LHV
    efficiency, exhaust temperature, exhaust mass flow) at the published
    pressure ratio and ISO ambient conditions, with compressor efficiency held
    at the stated assumption.
    """

    gas_path = model or Ge6b03GasPath(assumptions)
    eta_c = gas_path.assumptions.compressor_isentropic_efficiency
    base = GasPathParameters(
        air_mass_flow_kg_s=target.exhaust_mass_flow_kg_s * 0.98,
        firing_temperature_c=1100.0,
        compressor_isentropic_efficiency=eta_c,
        turbine_isentropic_efficiency=0.88,
        drivetrain_efficiency=0.98,
        pressure_ratio=target.pressure_ratio,
        ambient_temperature_c=target.ambient_temperature_c,
        ambient_pressure_bar=target.ambient_pressure_bar,
    )

    def params_from(x) -> GasPathParameters:
        return replace(
            base,
            air_mass_flow_kg_s=float(x[0]),
            firing_temperature_c=float(x[1]),
            turbine_isentropic_efficiency=float(x[2]),
            drivetrain_efficiency=float(x[3]),
        )

    def residuals(x):
        errors = relative_errors(gas_path.solve(params_from(x)), target)
        return list(errors.values())

    x0 = [
        base.air_mass_flow_kg_s,
        base.firing_temperature_c,
        base.turbine_isentropic_efficiency,
        base.drivetrain_efficiency,
    ]
    fit = least_squares(
        residuals,
        x0,
        bounds=([80.0, 900.0, 0.75, 0.90], [200.0, 1400.0, 0.95, 1.0]),
        x_scale=[10.0, 50.0, 0.02, 0.01],
        xtol=1e-12,
        ftol=1e-12,
        gtol=1e-12,
        diff_step=1e-4,
    )
    params = params_from(fit.x)
    point = gas_path.solve(params)
    return CalibrationResult(
        parameters=params,
        point=point,
        target=target,
        relative_errors=relative_errors(point, target),
        function_evaluations=int(fit.nfev),
        assumptions=(gas_path.assumptions.notes()),
    )


def _validate(params: GasPathParameters) -> None:
    if params.air_mass_flow_kg_s <= 0:
        raise ValueError("air_mass_flow_kg_s must be greater than zero")
    if params.pressure_ratio <= 1:
        raise ValueError("pressure_ratio must be greater than 1")
    if params.ambient_pressure_bar <= 0:
        raise ValueError("ambient_pressure_bar must be greater than zero")
    if params.firing_temperature_c <= params.ambient_temperature_c:
        raise ValueError("firing temperature must exceed ambient temperature")
    for name in (
        "compressor_isentropic_efficiency",
        "turbine_isentropic_efficiency",
        "drivetrain_efficiency",
    ):
        value = getattr(params, name)
        if not 0 < value <= 1:
            raise ValueError(f"{name} must be in (0, 1]")
