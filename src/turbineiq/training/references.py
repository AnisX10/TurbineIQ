"""Reference runs a trainee is compared with, on the same simulated plant.

* ``do_nothing``: no wash, no filter change (the unit still trips on high
  filter ΔP, as it would).
* ``advisor``: the twin's own health estimator and maintenance advisor, fed
  the same telemetry a trainee sees, with every recommendation approved at
  once. It does not read notices or know future prices.
* ``hindsight``: the best single time for the scenario's searched action
  (``[debrief] search``) on a grid, found by trying them all on the true
  plant. A trainee cannot know this in advance; it shows what was possible.

Every run follows dispatcher requests and is scored over the same horizon
(the session plus the common tail, see ``ScenarioRun.run_tail``). References
depend only on the scenario, so they are cached under
``data/generated/training/references/``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from pathlib import Path

from turbineiq.engineering.offdesign import Ge6b03OffDesign
from turbineiq.plant.simulator import Telemetry
from turbineiq.twin.advisor import FILTER, WASH, LossModel, MaintenanceAdvisor, Recommendation
from turbineiq.twin.estimator import HealthEstimate, HealthEstimator

from .engine import RunResult, ScenarioRun, result_of
from .scenario import Event, Scenario

REFERENCE_VERSION = 1
CACHE_DIR = Path("data/generated/training/references")
REFERENCE_LABELS = {
    "do_nothing": "Do nothing",
    "advisor": "Twin's advisor",
    "hindsight": "Best possible (hindsight)",
}


class ShadowAdvisor:
    """The twin watching a training unit: estimator plus maintenance advisor."""

    def __init__(self, scenario: Scenario) -> None:
        model = Ge6b03OffDesign()  # the twin's own model instance, never the plant's
        self.estimator = HealthEstimator(offdesign=model)
        self.advisor = MaintenanceAdvisor(LossModel(model, scenario.economics))
        if scenario.hours_since_wash is not None:
            self.advisor.assume_history(
                WASH, scenario.start - timedelta(hours=scenario.hours_since_wash)
            )
        if scenario.hours_since_filter_change is not None:
            self.advisor.assume_history(
                FILTER, scenario.start - timedelta(hours=scenario.hours_since_filter_change)
            )
        self.last_estimate: HealthEstimate | None = None

    def update(self, telemetry: Telemetry) -> list[Recommendation]:
        self.last_estimate = self.estimator.update(telemetry.to_message())
        return self.advisor.update(self.last_estimate, telemetry.tags)

    def on_maintenance(self, kind: str, time) -> None:
        self.estimator.on_maintenance(kind)
        self.advisor.on_maintenance(kind, time)

    def on_refused(self, kind: str) -> None:
        self.advisor.on_decision(kind, approved=False)

    def cost_of_waiting(self) -> dict:
        """What waiting costs now, by the advisor's figures (empty until its first estimate)."""

        f = self.advisor.last_figures
        if not f:
            return {}
        return {
            "wash": {
                "loss_rate_usd_h": f["wash_loss_rate_usd_h"],
                "loss_since_last_usd": f["wash_loss_since_last_usd"],
                "action_cost_usd": f["wash_cost_usd"],
            },
            "filter": {
                "loss_rate_usd_h": f["filter_loss_rate_usd_h"],
                "loss_since_last_usd": f["filter_loss_since_last_usd"],
                "action_cost_usd": f["filter_cost_usd"],
            },
            "operating_point": f["operating_point"],
            "placeholder_economics": f["economics"]["placeholder"],
        }


def follow_dispatch(run: ScenarioRun, current: float | None) -> float | None:
    """Hold the dispatcher's requested load, as the reference policies do. Returns it."""

    requested = run.dispatch_mw
    if requested != current:
        if requested is None:
            run.command({"command": "base_load"}, source="dispatch")
        else:
            run.command({"command": "load_setpoint", "mw": requested}, source="dispatch")
    return requested


def run_scripted(
    scenario: Scenario,
    actions: Sequence[tuple[float, dict]],
    label: str,
    events: tuple[Event, ...] | None = None,
    source: str = "policy",
    follow: bool = True,
) -> RunResult:
    """Send each command at the first interval starting at or after its hour."""

    run = ScenarioRun(scenario, events)
    pending = sorted(actions, key=lambda item: item[0])
    dispatch = None
    while not run.done:
        run.update_events()
        if follow:
            dispatch = follow_dispatch(run, dispatch)
        while pending and pending[0][0] <= run.elapsed_h + 1e-9:
            run.command(dict(pending.pop(0)[1]), source=source)
        run.step()
    return result_of(run, label)


def run_advisor(scenario: Scenario, events: tuple[Event, ...] | None = None) -> RunResult:
    logging.disable(logging.WARNING)
    try:
        run = ScenarioRun(scenario, events)
        shadow = ShadowAdvisor(scenario)
        approved: list[str] = []
        dispatch = None
        while not run.done:
            run.update_events()
            dispatch = follow_dispatch(run, dispatch)
            for kind in approved:
                if run.command({"command": kind}, source="policy").accepted:
                    shadow.on_maintenance(kind, run.sim.time)
                else:
                    shadow.on_refused(kind)
            out = run.step()
            approved = [rec.kind for rec in shadow.update(out.telemetry)]
        return result_of(run, "advisor", "Every recommendation approved at once.")
    finally:
        logging.disable(logging.NOTSET)


def _candidate(args: tuple[Scenario, tuple[Event, ...] | None, str, float | None]) -> RunResult:
    scenario, events, kind, at_h = args
    actions = [] if at_h is None else [(at_h, {"command": kind})]
    return run_scripted(scenario, actions, "hindsight", events)


def run_hindsight(
    scenario: Scenario, events: tuple[Event, ...] | None = None, workers: int | None = None
) -> RunResult | None:
    kind = scenario.debrief.search
    if kind is None:
        return None
    grid = scenario.debrief.grid_h
    times: list[float | None] = [None]
    t = 0.0
    while t < scenario.duration_h - 1e-9:
        times.append(t)
        t += grid
    jobs = [(scenario, events, kind, at) for at in times]
    if workers == 1:
        results = [_candidate(job) for job in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_candidate, jobs))
    best = max(results, key=lambda r: r.total_usd)
    what = "an offline wash" if kind == WASH else "a filter change"
    best.note = (
        f"Best of {len(times)} options: {what} at one of the times on a {grid:g} h grid, or none, "
        "chosen knowing what the plant would do."
    )
    return best


def references(
    scenario: Scenario,
    events: tuple[Event, ...] | None = None,
    cache_dir: Path = CACHE_DIR,
    workers: int | None = None,
    refresh: bool = False,
) -> dict[str, RunResult]:
    """The reference runs for a scenario (and its events), from the cache when possible."""

    path = cache_dir / f"{scenario.id}-{scenario.fingerprint(events)}-v{REFERENCE_VERSION}.json"
    if path.exists() and not refresh:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {name: RunResult.from_dict(value) for name, value in data.items()}
    results = {
        "do_nothing": run_scripted(scenario, [], "do_nothing", events),
        "advisor": run_advisor(scenario, events),
    }
    hindsight = run_hindsight(scenario, events, workers)
    if hindsight is not None:
        results["hindsight"] = hindsight
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({name: r.to_dict() for name, r in results.items()}, indent=1), encoding="utf-8"
    )
    return results


def main(argv: list[str] | None = None) -> None:
    """Compute (and cache) the reference runs, so a debrief does not wait for them."""

    import argparse
    import time

    from .scenario import SCENARIO_DIR, load_all

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("scenario", nargs="*", help="scenario ids (default: all)")
    parser.add_argument("--scenarios", type=Path, default=SCENARIO_DIR)
    parser.add_argument("--cache", type=Path, default=CACHE_DIR)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args(argv)
    scenarios = load_all(args.scenarios)
    for scenario_id in args.scenario or sorted(scenarios):
        started = time.monotonic()
        results = references(
            scenarios[scenario_id], cache_dir=args.cache, workers=args.workers, refresh=args.refresh
        )
        totals = ", ".join(f"{name} {r.total_usd:,.0f}" for name, r in results.items())
        print(f"{scenario_id}: {totals} USD ({time.monotonic() - started:.0f} s)", flush=True)


if __name__ == "__main__":
    main()
