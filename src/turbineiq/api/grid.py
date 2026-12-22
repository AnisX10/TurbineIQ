"""Grid status for the live API: breakers, frequency and grid events (synthetic).

Everything here is read from the grid tags on the telemetry (``plant.grid``), so
it says what the switchyard's instruments show and nothing more. In a training
session it cannot give away what the scenario has planned.

An event is *detected*, not announced:

* ``line_trip``       the line breaker is open (a planned line outage looks the same)
* ``frequency_dip`` and ``high_frequency``  the frequency is outside the governor's
  deadband. A smaller excursion is not an event: the unit does not respond to it.
* ``voltage_sag``     the HV bus is energised and more than ``SAG_THRESHOLD_PU`` below nominal

A sample stands for the interval that ends at it, so ``started_at`` is the first
sample that shows the event and ``ended_at`` the first one that no longer does.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
from typing import Any

from turbineiq.plant.grid import DEADBAND_HZ, GRID_TAGS, HV_NOMINAL_KV, NOMINAL_HZ

# Well above the normal wander (0.4 %) plus the voltage reading's noise.
SAG_THRESHOLD_PU = 0.02
RECENT_EVENTS = 10

EVENT_LABELS = {
    "line_trip": "Line out",
    "frequency_dip": "Low grid frequency",
    "high_frequency": "High grid frequency",
    "voltage_sag": "Voltage sag",
}


def detect(tags: dict[str, float]) -> dict[str, str]:
    """The grid events one telemetry sample shows: kind to a short description."""

    if tags.get("LINE_BKR") == 0:
        # The bus is dead: there is no frequency or voltage to judge.
        return {"line_trip": "The outgoing line is open and the unit cannot export."}
    found = {}
    hz = tags.get("GRID_FREQ")
    if hz is not None and abs(hz - NOMINAL_HZ) > DEADBAND_HZ:
        kind = "frequency_dip" if hz < NOMINAL_HZ else "high_frequency"
        found[kind] = f"{hz:.2f} Hz, nominal {NOMINAL_HZ:g} Hz."
    kv = tags.get("HV_BUS_KV")
    if kv is not None and kv < HV_NOMINAL_KV * (1 - SAG_THRESHOLD_PU):
        found["voltage_sag"] = f"{kv:.1f} kV, {(1 - kv / HV_NOMINAL_KV) * 100:.0f} % below nominal."
    return found


def _breaker(value: float | None) -> str | None:
    return None if value is None else ("closed" if value >= 0.5 else "open")


class GridWatch:
    """Follows the telemetry and keeps the events in force and the recent ones. No locking."""

    def __init__(self) -> None:
        self._latest: dict | None = None
        self._time: datetime | None = None
        self._active: dict[str, dict] = {}
        self._ended: deque[dict] = deque(maxlen=RECENT_EVENTS)

    def update(self, message: dict) -> bool:
        """Take one telemetry message. True when the status now shows it, False when it carries
        no grid tags or is a repeat."""

        tags = message["tags"]
        if not any(tag in tags for tag in GRID_TAGS):
            return False
        time = datetime.fromisoformat(message["time"])
        if self._time is not None and time <= self._time:
            if time == self._time:
                return False
            # Simulated time went back: the simulator was restarted. Drop the old run's
            # events and carry on with this message as the first of the new run.
            self._active.clear()
            self._ended.clear()
        found = detect(tags)
        for kind in [k for k in self._active if k not in found]:
            event = self._active.pop(kind)
            self._ended.appendleft({**event, "ended_at": message["time"], "active": False})
        for kind, detail in found.items():
            event = self._active.get(kind) or {
                "id": f"{kind}-{message['time']}",
                "kind": kind,
                "label": EVENT_LABELS[kind],
                "started_at": message["time"],
                "ended_at": None,
                "active": True,
            }
            self._active[kind] = {**event, "detail": detail}
        self._latest, self._time = message, time
        return True

    def status(self) -> dict[str, Any]:
        latest = self._latest or {}
        tags = latest.get("tags", {})
        active = sorted(self._active.values(), key=lambda e: e["started_at"], reverse=True)
        return {
            "available": self._latest is not None,
            "synthetic": True,
            "time": latest.get("time"),
            "unit_status": latest.get("status"),
            "breakers": {
                "generator": _breaker(tags.get("GEN_BKR")),
                "line": _breaker(tags.get("LINE_BKR")),
            },
            "frequency_hz": tags.get("GRID_FREQ"),
            "hv_bus_kv": tags.get("HV_BUS_KV"),
            "export_mw": tags.get("EXPORT_MW"),
            "export_mvar": tags.get("EXPORT_MVAR"),
            "transformer_oil_c": tags.get("XFMR_OIL_T"),
            "events": (active + list(self._ended))[:RECENT_EVENTS],
        }
