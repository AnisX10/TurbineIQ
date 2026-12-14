"""Synthetic readings for the fuel gas skid, the generator and the lube oil coolers.

The simulator's physics stops at the gas turbine: fuel mass flow in, net output
out. The fuel gas skid and the generator still need something to show, so
these readings are *derived* from that operating point with simple, stated
relations. They are illustrative: the numbers are plausible for a unit of this
class, not modelled from a datasheet, and nothing in the twin's estimate or its
advice uses them. Every tag's description says "(synthetic)".

Fuel gas skid (pipeline gas, filter separators, heater, meter run, valves):

* ``FUEL_P``  supply pressure at the skid inlet: the pipeline pressure less a
  line loss that grows with the square of the flow.
* ``FUEL_T``  gas temperature after the heater: held at its set point above the
  dew point while gas flows; drifts toward ambient while the unit is offline.
* ``FUEL_VALVE``  gas control valve position: the flow as a share of the
  valve's capacity at the supply pressure.

Generator (air-cooled, two-pole, behind the load gear):

* ``GEN_KV``  terminal voltage: held by the voltage regulator, a little lower at
  high current.
* ``GEN_PF``  power factor: the dispatcher's reactive set point (0.9 lagging).
* ``GEN_AMPS``  stator current from output, voltage and power factor.
* ``GEN_WINDING_T`` and ``GEN_BRG_T``: ambient plus a rise with the square of
  the load (windings) or with speed and load (bearings), reached through a
  first-order lag, so they climb after a start and cool during an outage.

Lube oil system (shared by the turbine, load gear and generator bearings):

* ``LUBE_OIL_T``  oil header temperature after the air-cooled coolers: their
  fans hold it at the set point while the ambient leaves room, and it runs
  above the set point on the hottest afternoons (the coolers' approach to
  ambient). Offline, the oil drifts toward ambient.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

PIPELINE_BARG = 27.0
LINE_LOSS_BAR_AT_RATED = 1.6
RATED_FUEL_KG_S = 2.8
VALVE_CAPACITY_KG_S = 3.6
HEATER_SETPOINT_C = 55.0
RATED_KV = 11.5
REGULATION = 0.012  # voltage droop at rated current
POWER_FACTOR = 0.9
RATED_MVA = 52.0
WINDING_RISE_K = 62.0  # at rated current, above cooling air
BEARING_RISE_K = 38.0  # at full speed and rated load, above ambient
THERMAL_TAU_H = 1.2
FUEL_HEATER_TAU_H = 0.5
LUBE_OIL_SETPOINT_C = 54.0
LUBE_COOLER_APPROACH_K = 9.0  # the coolers can't take the oil closer than this to ambient
LUBE_OIL_TAU_H = 0.6


@dataclass
class AuxiliaryModel:
    """Holds the slow temperatures between steps (deterministic, no noise)."""

    winding_c: float | None = None
    bearing_c: float | None = None
    fuel_c: float | None = None
    lube_c: float | None = None

    def step(
        self,
        hours: float,
        ambient_c: float,
        fuel_kg_s: float | None,
        output_mw: float | None,
        power_factor: float | None = None,
    ) -> dict[str, float]:
        """True values for one step. ``fuel_kg_s`` and ``output_mw`` are None while offline.

        ``power_factor`` overrides the dispatcher's set point (plant.grid sets it
        while the regulator supports the voltage during a sag).
        """

        running = fuel_kg_s is not None and output_mw is not None
        flow = max(fuel_kg_s or 0.0, 0.0)
        mw = max(output_mw or 0.0, 0.0)

        line_loss = LINE_LOSS_BAR_AT_RATED * (flow / RATED_FUEL_KG_S) ** 2
        supply = PIPELINE_BARG - line_loss
        values = {"FUEL_P": supply}

        fuel_target = HEATER_SETPOINT_C if running else ambient_c
        load = mw / (RATED_MVA * POWER_FACTOR)
        winding_target = ambient_c + (WINDING_RISE_K * load**2 + 8.0 if running else 0.0)
        bearing_target = ambient_c + (BEARING_RISE_K * (0.7 + 0.3 * load) if running else 0.0)
        self.fuel_c = _lag(self.fuel_c, fuel_target, hours, FUEL_HEATER_TAU_H)
        self.winding_c = _lag(self.winding_c, winding_target, hours, THERMAL_TAU_H)
        self.bearing_c = _lag(self.bearing_c, bearing_target, hours, THERMAL_TAU_H)
        values["FUEL_T"] = self.fuel_c
        values["GEN_WINDING_T"] = self.winding_c
        values["GEN_BRG_T"] = self.bearing_c
        lube_target = (
            max(LUBE_OIL_SETPOINT_C, ambient_c + LUBE_COOLER_APPROACH_K) if running else ambient_c
        )
        self.lube_c = _lag(self.lube_c, lube_target, hours, LUBE_OIL_TAU_H)
        values["LUBE_OIL_T"] = self.lube_c
        if not running:
            return values  # valve shut, generator off the bus: nothing to read

        # Valve capacity scales with the supply pressure (choked flow, roughly).
        capacity = VALVE_CAPACITY_KG_S * supply / PIPELINE_BARG
        values["FUEL_VALVE"] = min(100.0, 100.0 * flow / capacity)
        pf = POWER_FACTOR if power_factor is None else power_factor
        kv = RATED_KV * (1.0 - REGULATION * load)
        values["GEN_KV"] = kv
        values["GEN_PF"] = pf
        values["GEN_AMPS"] = mw * 1000.0 / (math.sqrt(3.0) * kv * pf)
        return values


def _lag(current: float | None, target: float, hours: float, tau_h: float) -> float:
    if current is None:
        return target
    return target + (current - target) * math.exp(-hours / tau_h)
