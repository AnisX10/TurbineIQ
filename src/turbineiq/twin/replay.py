"""Loop B: run the twin on recorded plant data, advisory only.

    python -m turbineiq.twin.replay export.csv --mapping mapping.json --out estimates.csv

A historian or DCS export (CSV) is mapped onto the TurbineIQ tag contract,
then replayed through the same health estimator, baseline and maintenance
advisor that run against the simulator. Nothing is sent anywhere:

* this module never opens a command topic or a control connection;
* recommendations are written to the output marked ``advisory`` and cannot
  be approved through the twin's approval path.

The estimator needs these tags: CTIM, AMB_P, FILTER_DP, IGV, DWATT (inputs)
and CTD, CPD, TTXM, FUEL_FLOW (measurements). A file without them cannot be
replayed (the public UCI 551 data set, for example, has no CTD or fuel flow).

Mapping file (JSON)::

    {
      "asset_id": "SITE-GT1",
      "time_column": "Timestamp",
      "timezone": "UTC",
      "tags": {
        "DWATT": {"column": "GT1_MW"},
        "CTD":   {"column": "GT1_CTD_F", "scale": 0.5555556, "offset": -17.7777778},
        "CPD":   {"column": "GT1_CPD_PSIG", "scale": 0.0689476, "plus": "AMB_P"}
      },
      "running_if": {"tag": "DWATT", "above": 5.0}
    }

Each value is converted as ``value * scale + offset`` into the contract units
(degC, bar absolute, mbar, deg, kg/s, MW; see ``plant/sensors.py``). A gauge
pressure becomes absolute with ``"plus": "AMB_P"``, which adds the measured
ambient pressure of the same row; a constant offset of 1.01325 bar would be
off by the weather (a few tens of mbar, about one CPD noise sigma).
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

import pandas as pd

from turbineiq.plant.bus import validate_telemetry
from turbineiq.plant.sensors import TAGS

from .advisor import Economics, LossModel, MaintenanceAdvisor
from .estimator import HEALTH_PARAMETERS, INPUT_TAGS, MEASURED_TAGS, HealthEstimator
from .site import SiteProfile

REQUIRED_TAGS = frozenset(INPUT_TAGS) | frozenset(MEASURED_TAGS) | {"AMB_T"}


@dataclass(frozen=True)
class TagSource:
    column: str
    scale: float = 1.0
    offset: float = 0.0
    plus: str | None = None


@dataclass(frozen=True)
class Mapping:
    asset_id: str
    time_column: str
    tags: dict[str, TagSource]
    timezone: str = "UTC"
    running_tag: str = "DWATT"
    running_above: float = 5.0

    @classmethod
    def from_dict(cls, payload: dict) -> Mapping:
        tags = {}
        for tag, spec in payload["tags"].items():
            if tag not in TAGS:
                raise ValueError(f"{tag} is not a TurbineIQ tag")
            tags[tag] = TagSource(
                column=str(spec["column"]),
                scale=float(spec.get("scale", 1.0)),
                offset=float(spec.get("offset", 0.0)),
                plus=spec.get("plus"),
            )
        for tag, source in tags.items():
            if source.plus is not None and (
                source.plus not in tags or tags[source.plus].plus is not None
            ):
                raise ValueError(f"{tag}: plus must name another mapped, direct tag")
        running = payload.get("running_if", {})
        return cls(
            asset_id=str(payload["asset_id"]),
            time_column=str(payload["time_column"]),
            tags=tags,
            timezone=str(payload.get("timezone", "UTC")),
            running_tag=str(running.get("tag", "DWATT")),
            running_above=float(running.get("above", 5.0)),
        )

    @classmethod
    def load(cls, path: Path) -> Mapping:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def missing(self) -> set[str]:
        return set(REQUIRED_TAGS) - set(self.tags)


def messages(frame: pd.DataFrame, mapping: Mapping) -> Iterator[dict]:
    """Contract telemetry messages from a recorded frame, in time order."""

    missing = mapping.missing()
    if missing:
        raise ValueError(f"mapping lacks tags the estimator needs: {sorted(missing)}")
    absent = {s.column for s in mapping.tags.values()} - set(frame.columns)
    if absent or mapping.time_column not in frame.columns:
        raise ValueError(f"columns not in the file: {sorted(absent | {mapping.time_column})}")

    times = pd.to_datetime(frame[mapping.time_column])
    if times.dt.tz is None:
        times = times.dt.tz_localize(mapping.timezone)
    order = times.sort_values().index
    for seq, index in enumerate(order, start=1):
        tags = {}
        for tag, source in sorted(mapping.tags.items(), key=lambda item: item[1].plus is not None):
            raw = pd.to_numeric(frame.at[index, source.column], errors="coerce")
            value = float(raw) * source.scale + source.offset
            if source.plus is not None:
                value += tags.get(source.plus, math.nan)
            if math.isfinite(value):
                tags[tag] = value
        running = tags.get(mapping.running_tag, -math.inf) > mapping.running_above
        yield validate_telemetry(
            {
                "time": times[index].isoformat(),
                "asset_id": mapping.asset_id,
                "seq": seq,
                "status": "running" if running else "stopped",
                "tags": tags,
            }
        )


def replay(
    stream: Iterator[dict],
    estimator: HealthEstimator,
    advisor: MaintenanceAdvisor | None = None,
    baseline_samples: int = 48,
) -> Iterator[dict]:
    """Estimates (and advisory recommendations) for each recorded sample."""

    if estimator.baseline is None and baseline_samples:
        estimator.begin_baseline(baseline_samples)
    for message in stream:
        estimate = estimator.update(message)
        row = {
            "time": estimate.time.isoformat(),
            "status": estimate.status,
            "reference": estimate.reference,
            **{f"{n}": estimate.mean[n] for n in HEALTH_PARAMETERS},
            **{f"{n}_std": estimate.std[n] for n in HEALTH_PARAMETERS},
            "parity_statistic": estimate.parity_statistic,
            "sensor_alarm": estimate.alarm is not None,
            "advisory_recommendation": None,
        }
        if advisor is not None:
            recs = advisor.update(estimate, message["tags"])
            if recs:
                row["advisory_recommendation"] = json.dumps(
                    [
                        {"kind": r.kind, "advisory": True, "justification": r.justification}
                        for r in recs
                    ]
                )
                # Advisory: nobody acts on it here, so do not hold it pending.
                for r in recs:
                    advisor.on_decision(r.kind, approved=False)
        yield row


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv", type=Path)
    parser.add_argument("--mapping", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--baseline-samples", type=int, default=48)
    parser.add_argument("--no-advice", action="store_true")
    parser.add_argument(
        "--site", type=Path, default=None, help="site profile JSON (filter, cooler, isotherm)"
    )
    args = parser.parse_args(argv)

    mapping = Mapping.load(args.mapping)
    frame = pd.read_csv(args.csv)
    stream = messages(frame, mapping)
    first = next(stream, None)  # checks the mapping before the model is built
    if first is None:
        raise ValueError(f"{args.csv} has no rows")
    profile = SiteProfile.load(args.site) if args.site else SiteProfile()
    estimator = HealthEstimator()
    estimator.model.limits = profile.control_limits(estimator.model.limits)
    advisor = (
        None
        if args.no_advice
        else MaintenanceAdvisor(LossModel(estimator.model, Economics()), profile.advisor_config())
    )
    rows = list(replay(chain([first], stream), estimator, advisor, args.baseline_samples))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(args.out, index=False)
    advice = sum(1 for r in rows if r["advisory_recommendation"])
    print(f"replayed {len(rows)} samples for {mapping.asset_id}; {advice} advisory notes")


if __name__ == "__main__":
    main()
