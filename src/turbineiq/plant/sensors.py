"""Sensor model: the only view of the plant the twin is allowed to see."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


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
}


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
        self._elapsed_h = 0.0

    def tick(self, hours: float) -> None:
        self._elapsed_h += hours

    def measure(self, true_values: dict[str, float]) -> dict[str, float]:
        """Measure every tag; all true values must be present."""

        missing = set(TAGS) - set(true_values)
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
            sigma = spec.noise_std * abs(value) if spec.relative else spec.noise_std
            drifting_h = max(self._elapsed_h - self.drift_start_h, 0.0)
            drift = self.drift_per_hour.get(tag, 0.0) * drifting_h
            readings[tag] = value + drift + float(self._rng.normal(0.0, sigma))
        return readings
