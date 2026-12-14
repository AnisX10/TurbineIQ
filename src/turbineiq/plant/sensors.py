"""Sensor model: the only view of the plant the twin is allowed to see."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import grid


@dataclass(frozen=True)
class TagSpec:
    unit: str
    description: str
    noise_std: float
    relative: bool = False


# Typical gas-path measurements. Names are TurbineIQ tags, loosely modelled on
# common GE Mark conventions noted in brackets; they are not a real tag list.
TAGS: dict[str, TagSpec] = {
    "AMB_T": TagSpec("degC", "Ambient temperature", 0.2),
    "AMB_P": TagSpec("bar", "Ambient pressure", 0.0005),
    "FILTER_DP": TagSpec("mbar", "Inlet filter differential pressure", 0.3),
    "CTIM": TagSpec("degC", "Compressor inlet temperature [CTIM]", 0.3),
    "CTD": TagSpec("degC", "Compressor discharge temperature [CTD]", 0.8),
    "CPD": TagSpec("bar", "Compressor discharge pressure [CPD]", 0.02),
    "IGV": TagSpec("deg", "IGV closure from fully open [from CSGV]", 0.1),
    "FUEL_FLOW": TagSpec("kg/s", "Fuel gas mass flow [from FQG]", 0.003, relative=True),
    "TTXM": TagSpec("degC", "Mean exhaust temperature [TTXM]", 1.5),
    "DWATT": TagSpec("MW", "Generator output [DWATT]", 0.002, relative=True),
    # Synthetic auxiliary tags (plant.auxiliary): derived from the operating point so the fuel gas
    # skid and the generator have readings to show. Illustrative, not modelled physics; no part of
    # the twin's estimate or advice uses them.
    "FUEL_P": TagSpec("barg", "Fuel gas supply pressure at the skid (synthetic)", 0.05),
    "FUEL_T": TagSpec("degC", "Fuel gas temperature after the heater (synthetic)", 0.4),
    "FUEL_VALVE": TagSpec("%", "Gas control valve position (synthetic)", 0.3),
    "GEN_KV": TagSpec("kV", "Generator terminal voltage (synthetic)", 0.02),
    "GEN_AMPS": TagSpec("A", "Generator stator current (synthetic)", 0.003, relative=True),
    "GEN_PF": TagSpec("-", "Generator power factor (synthetic)", 0.002),
    "GEN_WINDING_T": TagSpec("degC", "Generator stator winding temperature (synthetic)", 0.5),
    "GEN_BRG_T": TagSpec("degC", "Generator bearing metal temperature (synthetic)", 0.4),
    "LUBE_OIL_T": TagSpec("degC", "Lube oil header temperature after the coolers (synthetic)", 0.3),
    # Synthetic switchyard and grid tags (plant.grid): illustrative relations past the generator
    # terminals. No part of the twin's estimate or advice uses them.
    "GRID_FREQ": TagSpec("Hz", "Grid frequency at the HV bus (synthetic)", 0.002),
    "HV_BUS_KV": TagSpec("kV", "HV bus voltage (synthetic)", 0.1),
    "EXPORT_MW": TagSpec("MW", "Active power exported to the line (synthetic)", 0.002, relative=True),
    "EXPORT_MVAR": TagSpec("MVAr", "Reactive power exported to the line (synthetic)", 0.1),
    "XFMR_OIL_T": TagSpec("degC", "Step-up transformer top-oil temperature (synthetic)", 0.3),
    "GEN_BKR": TagSpec("-", "Generator breaker, 1 closed 0 open (synthetic)", 0.0),
    "LINE_BKR": TagSpec("-", "Line breaker, 1 closed 0 open (synthetic)", 0.0),
}

# Measured with a random stream of their own, so adding them leaves every other tag's
# readings (and every seeded result built on them) exactly as before.
AUX_TAGS = frozenset(
    (
        "FUEL_P",
        "FUEL_T",
        "FUEL_VALVE",
        "GEN_KV",
        "GEN_AMPS",
        "GEN_PF",
        "GEN_WINDING_T",
        "GEN_BRG_T",
        "LUBE_OIL_T",
    )
)
# Grid tags (plant.grid) also have a stream of their own, for the same reason.
GRID_TAGS = frozenset(grid.GRID_TAGS)
# Tags whose true value is a state (breakers): read exactly, with no noise or drift.
STATE_TAGS = frozenset(("GEN_BKR", "LINE_BKR"))


FAULT_MODES = ("drift", "stuck")


@dataclass
class SensorModel:
    """Adds seeded Gaussian noise and optional slow drift to true values."""

    seed: int = 7
    drift_per_hour: dict[str, float] = field(default_factory=dict)
    # Drift starts after this many hours (0 = from the start).
    drift_start_h: float = 0.0

    def __post_init__(self) -> None:
        unknown = set(self.drift_per_hour) - set(TAGS)
        if unknown:
            raise ValueError(f"unknown tags in drift: {sorted(unknown)}")
        self._rng = np.random.default_rng(self.seed)
        self._aux_rng = np.random.default_rng([self.seed, 1])
        self._grid_rng = np.random.default_rng([self.seed, 3])
        self._elapsed_h = 0.0
        # Instrument faults started during a run (training scenarios): tag ->
        # [mode, start hour, drift per hour, value held by a stuck sensor].
        self._faults: dict[str, list] = {}

    def tick(self, hours: float) -> None:
        self._elapsed_h += hours

    def set_fault(self, tag: str, mode: str, rate_per_h: float = 0.0) -> None:
        """From now on, ``tag`` drifts by ``rate_per_h`` or sticks at its next reading."""

        if tag not in TAGS:
            raise ValueError(f"unknown tag {tag!r}")
        if mode not in FAULT_MODES:
            raise ValueError(f"fault mode must be one of {FAULT_MODES}")
        self._faults[tag] = [mode, self._elapsed_h, float(rate_per_h), None]

    def clear_fault(self, tag: str) -> None:
        """The instrument is repaired: readings are true values plus noise again."""

        self._faults.pop(tag, None)

    @property
    def faults(self) -> tuple[str, ...]:
        return tuple(sorted(self._faults))

    def measure(self, true_values: dict[str, float]) -> dict[str, float]:
        """Measure every tag; all true values must be present."""

        missing = set(TAGS) - AUX_TAGS - GRID_TAGS - set(true_values)
        if missing:
            raise ValueError(f"missing true values for tags: {sorted(missing)}")
        return self.measure_subset(true_values)

    def measure_subset(self, true_values: dict[str, float]) -> dict[str, float]:
        """Measure only the tags given (for example ambient tags while offline)."""

        unknown = set(true_values) - set(TAGS)
        if unknown:
            raise ValueError(f"unknown tags: {sorted(unknown)}")
        readings = {}
        for tag, spec in TAGS.items():
            if tag not in true_values:
                continue
            value = float(true_values[tag])
            if tag in STATE_TAGS:
                readings[tag] = value  # a breaker's position is read, not measured
                continue
            sigma = spec.noise_std * abs(value) if spec.relative else spec.noise_std
            drifting_h = max(self._elapsed_h - self.drift_start_h, 0.0)
            drift = self.drift_per_hour.get(tag, 0.0) * drifting_h
            # Noise is drawn for every tag measured, faulty or not, so a fault does not
            # shift the noise of the other tags.
            if tag in GRID_TAGS:
                rng = self._grid_rng
            else:
                rng = self._aux_rng if tag in AUX_TAGS else self._rng
            reading = value + drift + float(rng.normal(0.0, sigma))
            fault = self._faults.get(tag)
            if fault is not None:
                mode, started_h, rate, held = fault
                if mode == "drift":
                    reading += rate * (self._elapsed_h - started_h)
                else:
                    if held is None:
                        fault[3] = held = reading
                    reading = held
            readings[tag] = reading
        return readings
