"""Gate 5: does the twin's maintenance advice beat a fixed calendar?

    python -m turbineiq.validation.gate5 [--days 365] [--seeds 4] [--out data/generated/gate5]
                                         [--site site.json] [--stress NAME]

Finished runs are appended to ``<out>/runs.jsonl``; a rerun skips them, so
an interrupted run can simply be started again.

One simulated year per run, telemetry every 4 h. Policies:

* ``twin``: the health estimator (48 h baseline) feeds the maintenance
  advisor. Each recommendation is approved at once. That stands in for a
  person who agrees with the advice; the harness never acts without a
  recommendation.
* ``calendar_30d``: offline wash every 30 days, filter change at the common
  20 mbar high-ΔP alarm. This is the gated reference, chosen before the run.
* ``calendar_60d``: the best calendar of the first, single-seed run, for
  context. (15 and 90 days were clearly worse there and are not rerun.)

Three environments, all assumptions:

* ``constant``: base load, the same fouling all year;
* ``dust_season``: base load, a 90-day dust season with faster fouling and
  filter loading;
* ``daily_cycle``: base load by day, 30 MW from 20:00 to 08:00, the same
  fouling all year.

Each seed draws its own plant: fouling speed and depth, wash effectiveness,
filter loading speed, and (with a dust season) its start and severity. The
calendar policies run the same plant, so every comparison is paired. A seed
also sets the sensor noise.

The score is net margin from the *true* plant output and fuel (simulator
truth), minus the direct cost of each action (a filter trip costs a filter).
Lost margin during downtime is counted, because the unit produces nothing
while offline. The gate passes if the twin's net margin beats
``calendar_30d`` in every environment on average over the seeds; the number
of seeds it wins is reported alongside.

``--crews NAME`` limits when a wash or filter change can start to the shifts of a
synthetic crew roster (``plant.field_service.ROSTERS``). A refused job is asked for
again at the next step, so a calendar wash that falls on a blocked slot moves to the
next free one, and a twin recommendation waits the same way. Without it (or with
``unlimited``) every result is exactly as before Phase 9a.

``--grid tight_grid`` adds a synthetic grid calendar (``plant.grid.GRID_CALENDARS``): the
grid operator refuses an outage on tight days, and the line is out in planned outages
(known two weeks ahead) and short unplanned trips. Under crews or a grid calendar the twin
plans its washes (``twin.planner``): once the advisor says a wash is due, it books the
allowed slot with the lowest cycle cost rate, and a line outage is a free window.
``--planner on|off`` forces the planner either way. Calendar policies never plan; they
retry at each step as above. Without ``--grid`` and ``--crews`` nothing changes.

``--climate hassi_rmel`` (Phase 11) runs the unit in a real site's climate
(``plant.site_climate``): ambient temperature and pressure fitted to station reports, and
dust days drawn from the site's monthly dust frequency. Dust days speed up filter loading
and compressor fouling together; over a year the dust is the same amount as without it.
Without ``--climate`` (or with ``generic``) nothing changes.

``--policies`` picks what to run: ``twin`` and ``calendar_<N>d`` for each candidate interval of
the research protocol (20, 30, 45, 60, 90 and 120 days). With more than one calendar, the
summary also ranks the calendars (``best_calendar``: on the tuning seeds this is the protocol's
``calendar_tuned``) and compares the twin with the hindsight calendar, the best interval for
each plant chosen after the fact. The default (twin, 30 and 60 days) is the run as before.

``--stress NAME`` reruns the comparison with one simulator assumption pushed
up or down (see ``STRESS``), to find where the advice stops paying. The
calendars face the same plant and prices; the advisor is told the prices,
as a site would, but not the plant's fouling or wash recovery.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import statistics
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from turbineiq.engineering.offdesign import Ge6b03OffDesign
from turbineiq.plant.degradation import DegradationRates
from turbineiq.plant.field_service import ROSTERS as ROSTER_NAMES
from turbineiq.plant.field_service import CrewRoster, roster
from turbineiq.plant.grid import GRID_CALENDARS, grid_calendar
from turbineiq.plant.sensors import SensorModel
from turbineiq.plant.simulator import FILTER_TRIP, RUNNING, PlantSimulator
from turbineiq.plant.site_climate import SITE_CLIMATES, site_climate
from turbineiq.twin.advisor import (
    FILTER,
    WASH,
    AdvisorConfig,
    Economics,
    LossModel,
    MaintenanceAdvisor,
)
from turbineiq.twin.estimator import HealthEstimator
from turbineiq.twin.planner import PlannerConfig, WashPlanner
from turbineiq.twin.site import SiteProfile

STEP_H = 4
BASELINE_SAMPLES = 12  # 48 h at 4 h steps
FILTER_ALARM_MBAR = 20.0
ENVIRONMENTS = ("constant", "dust_season", "daily_cycle")
POLICIES = ("twin", "calendar_30d", "calendar_60d")  # the default run, as before Phase 10
# Candidate calendar intervals of the research protocol (docs/project/RESEARCH_ROADMAP.md).
CALENDAR_INTERVALS_D = (20, 30, 45, 60, 90, 120)
CALENDAR_POLICIES = tuple(f"calendar_{days}d" for days in CALENDAR_INTERVALS_D)
KNOWN_POLICIES = ("twin", *CALENDAR_POLICIES)
PART_LOAD_MW = 30.0
# Samples (by the hour their 4 h interval ends) run at part load in daily_cycle.
PART_LOAD_END_HOURS = (0, 4, 8)


@dataclass(frozen=True)
class Stress:
    """One assumption pushed away from the base case."""

    description: str
    fouling_speed: float = 1.0  # > 1: fouling builds faster (shorter time constant)
    fouling_depth: float = 1.0  # > 1: more output lost when fully fouled
    wash_residual: tuple[float, float] | None = None  # range of fouling a wash leaves
    economics: dict | None = None  # overrides of Economics fields


STRESS: dict[str, Stress] = {
    "base": Stress("base case (no change)"),
    "slow_fouling": Stress("fouling half as fast and half as deep", 0.5, 0.5),
    "fast_fouling": Stress("fouling twice as fast and 1.5 times as deep", 2.0, 1.5),
    "poor_wash": Stress("a wash leaves 30-50 % of the fouling (base 8-25 %)", wash_residual=(0.30, 0.50)),
    # Base margin is about 18 USD/MWh (heat rate about 11 GJ/MWh at 2.85 USD/GJ).
    "cheap_power": Stress("power at 40 USD/MWh (base 50)", economics={"power_price_per_mwh": 40.0}),
    "dear_power": Stress("power at 80 USD/MWh (base 50)", economics={"power_price_per_mwh": 80.0}),
    "export_gas": Stress(
        "gas at 8 USD/GJ and power at 110 USD/MWh (base 2.85 and 50)",
        economics={"fuel_price_per_gj": 8.0, "power_price_per_mwh": 110.0},
    ),
    # The grid study (docs/project/GRID_STUDY_PLAN.md).
    "long_stop": Stress("a wash stops the unit for 24 h (base 8)", economics={"wash_downtime_h": 24.0}),
    "no_fouling": Stress("the compressor never fouls (a reference)", fouling_depth=0.0),
    "dear_wash": Stress("a wash costs 30k USD (base 15k)", economics={"wash_direct_cost": 30_000.0}),
}


# ``--stress drawn``: every plant draws its own changed conditions (docs/project/ADAPTIVITY_PROTOCOL.md).
DRAWN = "drawn"
GAS_HEAT_RATE_GJ_PER_MWH = 11.0  # the unit's approximate heat rate, to keep a drawn price worth running for


def drawn_conditions(seed: int) -> Stress:
    """This seed's changed conditions, the same in every load pattern.

    A random stream of its own, so the plant behind the seed stays the same.
    """

    rng = np.random.default_rng([seed, 20261226])

    def between(low: float, high: float) -> float:
        return float(np.exp(rng.uniform(np.log(low), np.log(high))))

    speed, depth = between(0.5, 2.0), between(0.5, 1.5)
    residual = (0.30, 0.50) if seed % 2 else (0.08, 0.25)  # odd seeds wash poorly: an exact half
    gas = between(2.85, 8.0)
    return Stress(
        DRAWN,
        fouling_speed=speed,
        fouling_depth=depth,
        wash_residual=residual,
        economics={
            "fuel_price_per_gj": gas,
            "power_price_per_mwh": gas * GAS_HEAT_RATE_GJ_PER_MWH + between(12.0, 40.0),
            "wash_direct_cost": between(10_000.0, 30_000.0),
        },
    )


def plant_rates(
    environment: str, seed: int, site: SiteProfile | None = None, stress: Stress | None = None
) -> DegradationRates:
    """This seed's plant: nominal rates scaled by seeded draws (assumptions).

    With a site profile, the filter starts from the site's clean pressure drop
    and loads at the site's measured rate (still scaled by the seed's draw).
    """

    rng = np.random.default_rng(seed)
    nominal = DegradationRates() if site is None else site.degradation_rates()
    depth = float(np.exp(rng.normal(0.0, 0.2)))
    rates = replace(
        nominal,
        fouling_time_constant_h=nominal.fouling_time_constant_h * float(np.exp(rng.normal(0, 0.3))),
        fouling_flow_asymptote=nominal.fouling_flow_asymptote * depth,
        fouling_efficiency_asymptote=nominal.fouling_efficiency_asymptote * depth,
        wash_residual_fraction=float(rng.uniform(0.08, 0.25)),
        filter_loading_mbar_per_h=nominal.filter_loading_mbar_per_h
        * float(np.exp(rng.normal(0.0, 0.25))),
    )
    start, multiplier = int(rng.integers(30, 121)), float(rng.uniform(2.0, 4.0))
    if environment == "dust_season":
        rates = replace(rates, dust_season=(start, start + 90, multiplier))
    if stress is not None:
        # Applied after the seed's draws so every scenario keeps the same plants.
        rates = replace(
            rates,
            fouling_time_constant_h=rates.fouling_time_constant_h / stress.fouling_speed,
            fouling_flow_asymptote=rates.fouling_flow_asymptote * stress.fouling_depth,
            fouling_efficiency_asymptote=rates.fouling_efficiency_asymptote * stress.fouling_depth,
        )
        if stress.wash_residual is not None:
            low, high = stress.wash_residual
            fraction = (rates.wash_residual_fraction - 0.08) / (0.25 - 0.08)
            rates = replace(rates, wash_residual_fraction=low + fraction * (high - low))
    return rates


@dataclass
class PolicyResult:
    policy: str
    environment: str
    seed: int
    days: int
    net_margin_usd: float
    energy_mwh: float
    fuel_gj: float
    washes: int
    filter_changes: int
    filter_trips: int
    direct_cost_usd: float
    offline_h: float
    wash_days: list[int]
    learned_wash_effectiveness: float | None = None
    # Phase 9a crew limits (None = no roster, as before). Waits are from the first refused
    # request to the start, over planned washes, plus a wash still waiting at the end. With
    # the Phase 10 planner, from the advisor's "due" to the start instead.
    crews: str | None = None
    crew_refusals: int = 0
    mean_wash_wait_h: float = 0.0
    max_wash_wait_h: float = 0.0
    # Phase 10: grid calendar (None = none, as before) and the wash planner (twin only).
    grid: str | None = None
    planner: bool = False
    grid_refusals: int = 0
    washes_in_line_outage: int = 0
    # Phase 11: a named site climate (None = the generic ambient, no dust days, as before).
    climate: str | None = None
    # The planner's look-ahead when the twin planned (None otherwise).
    planner_horizon_h: float | None = None
    # Which plant assumptions the run used (None = the generic ones), so that a resumed
    # folder never mixes them: the site profile's name and fingerprint, the stress case.
    site: str | None = None
    stress: str | None = None
    # Mean net margin of every 365-day window of a longer run (see ``rolling_year_margin``).
    # None: scored on the whole run, as before.
    rolling_year_usd: float | None = None
    # With it, the net margin of the first 365 days alone (the protocol's earlier score).
    first_year_usd: float | None = None
    # The adaptivity protocol: hour at which a calendar's washes start, and the twin's wash rule.
    calendar_hour: int = 0
    whole_cycle: bool = False
    # With ``rolling_year_usd``: the same mean over 365-day windows of energy, fuel and jobs.
    # The score is linear in the prices, so these four give it at any prices (``reprice``).
    rolling_year_amounts: dict[str, float] | None = None
    # Energy (MWh) and hours on line over the whole run, by month (12 rows) and by 4 h block of
    # the simulator's UTC day (6 columns). Any peak window can be read from them afterwards.
    energy_by_month_block: list[list[float]] | None = None
    online_h_by_month_block: list[list[float]] | None = None

    @property
    def score_usd(self) -> float:
        """What policies are compared on."""

        return self.net_margin_usd if self.rolling_year_usd is None else self.rolling_year_usd


def rolling_year_margin(net_by_day: list[float]) -> float:
    """Net margin of a year, averaged over every 365-day window of the run.

    ``net_by_day[d]`` is the net margin from the start to the end of day ``d + 1``. A year
    with one fixed end favours whoever happens not to have washed just before it: 20, 30,
    45, 60, 90 and 120 day calendars all wash on day 360, five days before the end of a
    365-day run, and get almost nothing back for it. Over two years there are 366 windows,
    each with all four seasons, and every one of these calendars is cut at each point of its cycle.
    """

    total = [0.0, *net_by_day]
    windows = len(net_by_day) - 365 + 1
    if windows < 1:
        raise ValueError(f"a rolling year needs at least 365 days, not {len(net_by_day)}")
    return statistics.fmean(total[d + 365] - total[d] for d in range(windows))


def reprice(result: PolicyResult, economics: Economics) -> float:
    """A calendar run's rolling-year score at other prices.

    Only for calendars: they never look at a price, so the plant's run stays the same. A twin
    would have washed at other times.
    """

    if result.policy == "twin":
        raise ValueError("a twin's decisions depend on the prices: run it again instead")
    return score_at(result, economics)


def score_at(result: PolicyResult, economics: Economics) -> float:
    """What the run's stored energy, fuel and jobs are worth at these prices, as a rolling-year score."""

    if result.rolling_year_amounts is None:
        raise ValueError("this run has no rolling-year amounts: run it again with --rolling-year")
    amounts = result.rolling_year_amounts
    return (
        amounts["energy_mwh"] * economics.power_price_per_mwh
        - amounts["fuel_gj"] * economics.fuel_price_per_gj
        - amounts["washes"] * economics.wash_direct_cost
        - amounts["filter_jobs"] * economics.filter_direct_cost
    )


def site_key(site: SiteProfile | None) -> str | None:
    if site is None:
        return None
    digest = hashlib.sha256(json.dumps(asdict(site), sort_keys=True, default=str).encode()).hexdigest()
    return f"{site.name}#{digest[:10]}"


def run_policy(
    policy: str,
    environment: str,
    days: int = 365,
    seed: int = 51,
    site: SiteProfile | None = None,
    stress: Stress | None = None,
    crews: str | None = None,
    grid: str | None = None,
    planner: str = "auto",
    planner_config: PlannerConfig | None = None,
    climate: str | None = None,
    rolling_year: bool = False,
    calendar_hour: int = 0,
    whole_cycle: bool = False,
) -> PolicyResult:
    """One run (a year by default) of one policy on this seed's plant.

    With a site profile, the calendar policies change the filter at the
    site's own change limit instead of the generic 20 mbar alarm, and the
    advisor uses the site's settings.

    ``calendar_<N>d`` washes every N days, at ``calendar_hour``. ``whole_cycle`` turns on
    the advisor's whole-cycle wash rule.

    With ``planner`` "auto" the twin plans its washes (``twin.planner``) whenever crews or
    a grid calendar limit them, "on" always, "off" never. A planned twin does not use the
    advisor's low-load hold: the planner prices the load at each slot instead.
    """

    logging.disable(logging.WARNING)
    economics = Economics(**(stress.economics or {})) if stress else Economics()
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    calendar = None if grid is None else grid_calendar(grid, seed, start, days)
    place = None if climate is None else site_climate(climate)
    sim = PlantSimulator(
        start=start,
        step_minutes=STEP_H * 60,
        seed=seed,
        rates=plant_rates(environment, seed, site, stress),
        sensors=SensorModel(seed=seed),
        wash_stop_h=economics.wash_downtime_h,
        crews=None if crews is None else (CrewRoster.unlimited() if crews == "unlimited" else roster(crews, seed)),
        grid_calendar=calendar,
        **(
            {}
            if place is None
            else {"ambient": place.ambient, "dust": place.dust_calendar(seed, start, days)}
        ),
    )
    if planner not in ("auto", "on", "off"):
        raise ValueError(f"planner must be auto, on or off, not {planner!r}")
    constrained = calendar is not None or crews not in (None, "unlimited")
    use_planner = policy == "twin" and (planner == "on" or (planner == "auto" and constrained))
    crew_refusals = grid_refusals = washes_in_outage = 0
    estimator = advisor = wash_planner = None
    wash_due: datetime | None = None  # when the advisor said a wash was due (planner only)
    planned_waits: list[float] = []
    if policy == "twin":
        twin_model = Ge6b03OffDesign()
        estimator = HealthEstimator(offdesign=twin_model)
        estimator.begin_baseline(BASELINE_SAMPLES)
        config = None if site is None else site.advisor_config()
        if whole_cycle:
            config = replace(config or AdvisorConfig(), wash_whole_cycle=True)
        if use_planner and (constrained or not whole_cycle):
            config = replace(config or AdvisorConfig(), wash_low_load_window_h=0.0)
        loss_model = LossModel(twin_model, economics)
        advisor = MaintenanceAdvisor(loss_model, config)
        if use_planner:
            wash_planner = WashPlanner(
                loss_model,
                replace(
                    planner_config or PlannerConfig(),
                    price_at_compressor_inlet=advisor.config.price_at_compressor_inlet,
                    part_load_igv_deg=advisor.config.part_load_igv_deg,
                ),
                crews=sim.crews,
                grid=calendar,
            )
    filter_alarm = FILTER_ALARM_MBAR if site is None else site.filter_change_dp_mbar
    interval_h = None if policy == "twin" else _interval_days(policy) * 24

    margin = energy = fuel = direct = offline = 0.0
    washes = filters = trips = 0
    wash_days: list[int] = []
    net_by_day: list[float] = []
    amounts_by_day: list[tuple[float, float, int, int]] = []  # cumulative, like net_by_day
    energy_blocks = [[0.0] * (24 // STEP_H) for _ in range(12)]
    online_blocks = [[0.0] * (24 // STEP_H) for _ in range(12)]
    filter_due = False  # a filter change the crews or the grid refused; asked again each step
    last_wash_h = calendar_hour  # so that every calendar wash starts at this hour
    steps = days * 24 // STEP_H
    tripped = False
    for step in range(steps):
        hour = step * STEP_H
        if environment == "daily_cycle":
            night = (hour + STEP_H) % 24 in PART_LOAD_END_HOURS
            setpoint = {"command": "load_setpoint", "mw": PART_LOAD_MW}
            sim.handle_command(setpoint if night else {"command": "base_load"})
        commands: list[str] = []
        if advisor is None:
            if hour - last_wash_h >= interval_h:
                commands.append(WASH)
            if sim.degradation.filter_dp_mbar >= filter_alarm:
                # The calendar policy reacts to the measured alarm, not truth;
                # the filter ΔP tag is a direct measurement, so this is fair.
                commands.append(FILTER)
        for kind in commands:
            result = sim.handle_command({"command": kind})
            crew_refusals += result.reason.startswith("no crew")
            grid_refusals += result.reason.startswith("grid")
            if result.accepted:
                if kind == WASH:
                    washes += 1
                    last_wash_h = hour
                    wash_days.append(hour // 24)
                    direct += economics.wash_direct_cost
                else:
                    filters += 1
                    direct += economics.filter_direct_cost

        telemetry, truth = sim.step()
        if truth.status == FILTER_TRIP and not tripped:
            trips += 1
            filter_due = False
            direct += economics.filter_direct_cost
            if advisor is not None:
                advisor.on_maintenance(FILTER, sim.time)
        tripped = truth.status == FILTER_TRIP
        if truth.status == RUNNING:
            mw = truth.true_tags["DWATT"]
            kg_s = truth.true_tags["FUEL_FLOW"]
            online_h = STEP_H * truth.online_fraction
            offline += STEP_H - online_h
            margin += economics.margin_per_h(mw, kg_s) * online_h
            energy += mw * online_h
            begun = start + timedelta(hours=hour)  # a sample stands for the interval that ends at it
            energy_blocks[begun.month - 1][begun.hour // STEP_H] += mw * online_h
            online_blocks[begun.month - 1][begun.hour // STEP_H] += online_h
            fuel += kg_s * 3600 * online_h * economics.fuel_lhv_mj_per_kg / 1000
        else:
            offline += STEP_H

        if advisor is not None:
            estimate = estimator.update(telemetry.to_message())
            settled = len(advisor.outcomes)
            recommendations = advisor.update(estimate, telemetry.tags)
            if len(advisor.outcomes) > settled:
                sim.maintenance_log.record_effectiveness(advisor.outcomes[-1].effectiveness)
            if wash_planner is not None:
                wash_planner.observe(sim.time, telemetry.status, telemetry.tags)
            for rec in recommendations:
                # Free of limits, a cycling unit keeps the plain rule and its low-load hold.
                own_timing = whole_cycle and advisor.cycling and not constrained
                if wash_planner is not None and rec.kind == WASH and not own_timing:
                    wash_due = sim.time  # approved; the planner picks the slot
                    continue
                # Harness approval (see module docstring); applied next step.
                result = sim.handle_command(rec.command)
                crew_refusals += result.reason.startswith("no crew")
                grid_refusals += result.reason.startswith("grid")
                if result.accepted:
                    if rec.kind == WASH:
                        washes += 1
                        wash_days.append(hour // 24)
                        direct += economics.wash_direct_cost
                    else:
                        filters += 1
                        direct += economics.filter_direct_cost
                    estimator.on_maintenance(rec.kind)
                    advisor.on_maintenance(rec.kind, sim.time)
                    filter_due = filter_due and rec.kind != FILTER
                else:
                    advisor.on_decision(rec.kind, approved=False)
                    filter_due = filter_due or rec.kind == FILTER
            if filter_due and telemetry.status != RUNNING:
                # Off line, the advisor has no estimate and says nothing. The calendars ask
                # again at every step, so the twin's refused filter change does too.
                if sim.handle_command({"command": FILTER}).accepted:
                    filter_due = False
                    filters += 1
                    direct += economics.filter_direct_cost
                    estimator.on_maintenance(FILTER)
                    advisor.on_maintenance(FILTER, sim.time)
            if wash_due is not None:
                plan = wash_planner.plan(sim.time, *advisor.wash_state(sim.time))
                if plan is not None and plan.start == sim.time:
                    result = sim.handle_command({"command": WASH})
                    crew_refusals += result.reason.startswith("no crew")
                    grid_refusals += result.reason.startswith("grid")
                    if result.accepted:
                        planned_waits.append((sim.time - wash_due).total_seconds() / 3600)
                        wash_due = None
                        washes += 1
                        washes_in_outage += plan.in_line_outage
                        wash_days.append(hour // 24)
                        direct += economics.wash_direct_cost
                        estimator.on_maintenance(WASH)
                        advisor.on_maintenance(WASH, sim.time)
        if (step + 1) % (24 // STEP_H) == 0:
            net_by_day.append(margin - direct)
            amounts_by_day.append((energy, fuel, washes, filters + trips))

    waits = [e.waited_h for e in sim.maintenance_log.entries if e.kind == WASH and e.cause == "planned"]
    if WASH in sim.open_requests:  # still waiting at the end of the run
        waits.append((sim.time - sim.open_requests[WASH]).total_seconds() / 3600)
    if wash_planner is not None:
        # A planned wash is never refused; it waits from the advisor's "due" to its slot.
        waits = planned_waits + (
            [] if wash_due is None else [(sim.time - wash_due).total_seconds() / 3600]
        )
    return PolicyResult(
        policy=policy,
        environment=environment,
        seed=seed,
        days=days,
        net_margin_usd=round(margin - direct, 0),
        energy_mwh=round(energy, 1),
        fuel_gj=round(fuel, 0),
        washes=washes,
        filter_changes=filters,
        filter_trips=trips,
        direct_cost_usd=round(direct, 0),
        offline_h=offline,
        wash_days=wash_days,
        learned_wash_effectiveness=None if advisor is None else round(advisor.effectiveness, 3),
        crews=crews,
        crew_refusals=crew_refusals,
        mean_wash_wait_h=round(statistics.fmean(waits), 1) if waits else 0.0,
        max_wash_wait_h=max(waits, default=0.0),
        grid=grid,
        planner=use_planner,
        grid_refusals=grid_refusals,
        washes_in_line_outage=washes_in_outage,
        climate=climate,
        planner_horizon_h=(planner_config or PlannerConfig()).horizon_h if use_planner else None,
        site=site_key(site),
        rolling_year_usd=round(rolling_year_margin(net_by_day), 0) if rolling_year else None,
        first_year_usd=round(net_by_day[364], 0) if rolling_year else None,
        calendar_hour=calendar_hour if advisor is None else 0,
        whole_cycle=whole_cycle and advisor is not None,
        rolling_year_amounts={
            name: round(rolling_year_margin([day[i] for day in amounts_by_day]), 6)
            for i, name in enumerate(("energy_mwh", "fuel_gj", "washes", "filter_jobs"))
        }
        if rolling_year
        else None,
        energy_by_month_block=[[round(v, 3) for v in row] for row in energy_blocks],
        online_h_by_month_block=[[round(v, 3) for v in row] for row in online_blocks],
    )


def _worker_init() -> None:
    """Give each worker process its own unit cache.

    TESPy builds a pint unit registry for every network and pint keeps it as a
    pickle in a shared cache folder. Worker processes writing and reading that
    file at the same moment crashed a long run (``EOFError: Ran out of input``),
    so on Linux (where pint follows XDG_CACHE_HOME) each worker gets a private cache folder.
    """

    if sys.platform != "win32":
        os.environ["XDG_CACHE_HOME"] = tempfile.mkdtemp(prefix="turbineiq-cache-")


def _run(args: tuple) -> PolicyResult:
    *job, site, stress, crews, grid, planner, climate, horizon_h, rolling_year, calendar_hour, whole_cycle = args
    drawn = stress == DRAWN
    if drawn:
        stress = drawn_conditions(job[-1])
    result = run_policy(
        *job,
        site=site,
        stress=stress,
        crews=crews,
        grid=grid,
        planner=planner,
        climate=climate,
        planner_config=None if horizon_h is None else PlannerConfig(horizon_h=horizon_h),
        rolling_year=rolling_year,
        calendar_hour=calendar_hour,
        whole_cycle=whole_cycle,
    )
    return replace(result, stress=DRAWN if drawn else next((name for name, s in STRESS.items() if s == stress), None))


def _policy(name: str) -> str:
    if name != "twin" and not re.fullmatch(r"calendar_[1-9]\d*d", name):
        raise argparse.ArgumentTypeError(f"unknown policy {name!r}: twin or calendar_<N>d")
    return name


def _interval_days(policy: str) -> int:
    return int(policy.split("_")[1].rstrip("d"))


def calendar_policies_in(results: list[PolicyResult]) -> list[str]:
    """Calendar policies present in the results, shortest interval first."""

    return sorted({r.policy for r in results if r.policy != "twin"}, key=_interval_days)


def summarise(results: list[PolicyResult]) -> dict:
    """Per environment: paired twin-minus-calendar gains against every calendar run, and,
    when more than one calendar interval was run, the calendar ranking and the hindsight
    calendar (the best interval for each plant, chosen after the fact)."""

    by_key = {(r.policy, r.environment, r.seed): r for r in results}
    calendars = calendar_policies_in(results)
    summary = {}
    for environment in ENVIRONMENTS:
        seeds = sorted({r.seed for r in results if r.environment == environment})
        if not seeds:
            continue
        rows = {}
        for reference in calendars:
            gains = [
                by_key["twin", environment, s].score_usd
                - by_key[reference, environment, s].score_usd
                for s in seeds
                if ("twin", environment, s) in by_key and (reference, environment, s) in by_key
            ]
            if gains:
                rows[reference] = _gain_row(gains)
        if len(calendars) > 1:
            rows.update(_calendar_ranking(by_key, environment, seeds, calendars))
        gate = rows.get("calendar_30d")
        rows["verdict"] = "pass" if gate and gate["mean_gain_usd"] > 0 else "FAIL"
        summary[environment] = rows
    return summary


def _calendar_ranking(by_key, environment, seeds, calendars) -> dict:
    """The tuning choice and the hindsight reference, over plants that ran every interval."""

    full = [s for s in seeds if all((c, environment, s) in by_key for c in calendars)]
    if not full:
        return {}
    means = {
        c: statistics.fmean(by_key[c, environment, s].score_usd for s in full)
        for c in calendars
    }
    best = max(calendars, key=lambda c: (means[c], -_interval_days(c)))  # tie: shorter
    out = {
        "calendar_means_usd": {c: round(m, 0) for c, m in means.items()},
        "calendar_seeds": len(full),
        # The protocol's calendar_tuned: chosen on the tuning seeds, then frozen for the test.
        "best_calendar": best,
    }
    hindsight = {
        s: max(calendars, key=lambda c, s=s: by_key[c, environment, s].score_usd)
        for s in full
    }
    gains = [
        by_key["twin", environment, s].score_usd
        - by_key[hindsight[s], environment, s].score_usd
        for s in full
        if ("twin", environment, s) in by_key
    ]
    if gains:
        out["hindsight"] = {
            **_gain_row(gains),
            "interval_by_seed": {str(s): hindsight[s] for s in full},
        }
    return out


def _gain_row(gains: list[float]) -> dict:
    half = _t90(len(gains)) * statistics.stdev(gains) / len(gains) ** 0.5 if len(gains) > 1 else None
    mean = statistics.fmean(gains)
    return {
        "mean_gain_usd": round(mean, 0),
        # 90 % interval of the mean gain (Student t over seeds).
        "mean_gain_ci90_usd": None if half is None else [round(mean - half, 0), round(mean + half, 0)],
        # 95 % intervals, as the research protocol asks (docs/project/RESEARCH_ROADMAP.md).
        **paired_intervals(gains),
        "min_gain_usd": round(min(gains), 0),
        "max_gain_usd": round(max(gains), 0),
        "seeds_won": sum(g > 0 for g in gains),
        "seeds": len(gains),
        "gains_usd": gains,
    }


BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261214


def paired_intervals(gains: list[float]) -> dict:
    """95 % intervals of the mean paired gain: Student t, and a percentile bootstrap as a check on skew.

    Both are None with fewer than two plants. The bootstrap uses a fixed seed, so a summary
    is reproducible from its runs.
    """

    n = len(gains)
    if n < 2:
        return {"mean_gain_ci95_usd": None, "mean_gain_boot95_usd": None, "median_gain_usd": None}
    from scipy.stats import t

    mean = statistics.fmean(gains)
    half = float(t.ppf(0.975, n - 1)) * statistics.stdev(gains) / n**0.5
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    values = np.asarray(gains, dtype=float)
    means = values[rng.integers(0, n, size=(BOOTSTRAP_RESAMPLES, n))].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return {
        "mean_gain_ci95_usd": [round(mean - half, 0), round(mean + half, 0)],
        "mean_gain_boot95_usd": [round(float(low), 0), round(float(high), 0)],
        "median_gain_usd": round(statistics.median(gains), 0),
    }


def _t90(n: int) -> float:
    from scipy.stats import t

    return float(t.ppf(0.95, n - 1))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--seeds", type=int, default=4)
    parser.add_argument("--first-seed", type=int, default=101)
    parser.add_argument("--environments", nargs="+", default=list(ENVIRONMENTS))
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/gate5"),
        help="folder for runs.jsonl (one line per finished run) and summary.json",
    )
    parser.add_argument(
        "--site",
        type=Path,
        default=None,
        help="site profile JSON: the plant's filter and the advisor's limits follow the site",
    )
    parser.add_argument(
        "--stress",
        choices=[*sorted(STRESS), DRAWN],
        default=None,
        help="push one simulator assumption up or down (see STRESS), or let every plant draw its own",
    )
    parser.add_argument(
        "--crews",
        choices=sorted(ROSTER_NAMES),
        default=None,
        help="limit job starts to a synthetic crew roster (Phase 9a); default: no limit",
    )
    parser.add_argument(
        "--grid",
        choices=sorted(GRID_CALENDARS),
        default=None,
        help="synthetic grid calendar: outages refused on tight days, line outages (Phase 10)",
    )
    parser.add_argument(
        "--planner",
        choices=("auto", "on", "off"),
        default="auto",
        help="twin wash planner: auto = only when crews or a grid calendar limit washes",
    )
    parser.add_argument(
        "--policies",
        nargs="+",
        type=_policy,
        default=list(POLICIES),
        help="policies to run: twin and calendar_<N>d; "
        "the first protocol's N are "
        + ", ".join(map(str, CALENDAR_INTERVALS_D))
        + " (default: twin, calendar_30d, calendar_60d)",
    )
    parser.add_argument(
        "--calendar-hour",
        type=int,
        choices=range(0, 24, STEP_H),
        default=0,
        help="hour of the day at which calendar washes start",
    )
    parser.add_argument(
        "--whole-cycle",
        action="store_true",
        help="the twin uses the advisor's whole-cycle wash rule",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="print no money, only counts and failures, so that a log shows no partial result",
    )
    parser.add_argument(
        "--planner-horizon-h",
        type=float,
        default=None,
        help="the wash planner's look-ahead in hours (default 96); the protocol tunes 48, 96, 168",
    )
    parser.add_argument(
        "--climate",
        choices=sorted(SITE_CLIMATES),
        default=None,
        help="site climate: ambient, pressure and dust days of a real place (Phase 11)",
    )
    parser.add_argument(
        "--rolling-year",
        action="store_true",
        help="score the mean of every 365-day window (the protocol: with --days 730) instead of the whole run",
    )
    args = parser.parse_args(argv)
    if args.rolling_year and args.days < 365:
        parser.error("--rolling-year needs --days 365 or more")
    if args.grid == "none":
        args.grid = None
    if args.climate == "generic":
        args.climate = None
    site = SiteProfile.load(args.site) if args.site else None
    stress = DRAWN if args.stress == DRAWN else STRESS[args.stress] if args.stress else None
    args.out.mkdir(parents=True, exist_ok=True)
    log = args.out / "runs.jsonl"

    # Resume: runs already in runs.jsonl are not repeated.
    results = [PolicyResult(**json.loads(line)) for line in _lines(log)]
    # A run with a different crew roster is a different run.
    done = {
        (r.policy, r.environment, r.days, r.seed)
        for r in results
        if _same_settings(r, args, site)
    }
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    # Twin runs take about four times longer; start them first.
    every = [(p, e, args.days, s) for p in args.policies for s in seeds for e in args.environments]
    if site is not None:
        print(f"site profile: {site.name}", flush=True)
    if args.crews is not None:
        print(f"crews: {args.crews}", flush=True)
    if args.grid is not None:
        print(f"grid calendar: {args.grid}", flush=True)
    if args.climate is not None:
        print(f"site climate: {args.climate}", flush=True)
    if stress is not None:
        what = "every plant draws its own conditions" if stress == DRAWN else stress.description
        print(f"stress: {args.stress}: {what}", flush=True)
    jobs = [job for job in every if job not in done]
    print(f"{len(done)} runs already done, {len(jobs)} to run", flush=True)
    with ProcessPoolExecutor(max_workers=args.workers, initializer=_worker_init) as pool:
        futures = [
            pool.submit(
                _run,
                (
                    *job,
                    site,
                    stress,
                    args.crews,
                    args.grid,
                    args.planner,
                    args.climate,
                    args.planner_horizon_h,
                    args.rolling_year,
                    args.calendar_hour,
                    args.whole_cycle,
                ),
            )
            for job in jobs
        ]
        failed = finished = 0
        for future in as_completed(futures):
            try:
                result = future.result()
            except Exception as error:  # keep the other runs of a long job
                failed += 1
                print(f"FAILED run: {error!r}", flush=True)
                continue
            results.append(result)
            with log.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(asdict(result)) + "\n")
            if args.quiet:
                finished += 1
                print(f"done: {finished} of {len(jobs)}", flush=True)
                continue
            print(
                f"done {result.policy} {result.environment} seed {result.seed}: "
                f"{result.net_margin_usd:,.0f} USD",
                flush=True,
            )

    wanted = [
        r
        for r in results
        if r.days == args.days
        and r.seed in seeds
        and r.environment in args.environments
        and r.policy in args.policies
        and _same_settings(r, args, site)
    ]
    summary = summarise(wanted)
    for environment, rows in ({} if args.quiet else summary).items():
        for reference in calendar_policies_in(wanted):
            r = rows.get(reference)
            if r:
                print(
                    f"{environment}: twin - {reference}: mean {r['mean_gain_usd']:+,.0f} USD, "
                    f"range {r['min_gain_usd']:+,.0f} to {r['max_gain_usd']:+,.0f}, "
                    f"won {r['seeds_won']}/{r['seeds']}"
                )
        if "best_calendar" in rows:
            print(f"{environment}: best calendar over {rows['calendar_seeds']} plants: {rows['best_calendar']}")
        h = rows.get("hindsight")
        if h:
            print(f"{environment}: twin - hindsight calendar: mean {h['mean_gain_usd']:+,.0f} USD")
        print(f"{environment}: {rows['verdict']}")
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    if failed:
        raise SystemExit(f"{failed} of {len(jobs)} runs failed; run the same command again to retry them")


def _same_settings(result: PolicyResult, args, site: SiteProfile | None) -> bool:
    """Was this stored run made with the plant, limits and scoring asked for now?"""

    return (
        result.crews == args.crews
        and result.grid == args.grid
        and result.climate == args.climate
        and result.stress == args.stress
        and result.site == site_key(site)
        and (result.rolling_year_usd is not None) == args.rolling_year
        and _planner_matches(result, args)
        and (
            result.whole_cycle == args.whole_cycle
            if result.policy == "twin"
            else result.calendar_hour == args.calendar_hour
        )
    )


def _planner_matches(result: PolicyResult, args) -> bool:
    """Is this stored run one the current planner setting would produce?"""

    if result.policy != "twin":
        return True
    wanted_h = getattr(args, "planner_horizon_h", None)
    if result.planner and (result.planner_horizon_h or 96.0) != (wanted_h or 96.0):
        return False
    if args.planner == "auto":
        return result.planner == (args.crews not in (None, "unlimited") or args.grid is not None)
    return result.planner == (args.planner == "on")


def _lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    main()
