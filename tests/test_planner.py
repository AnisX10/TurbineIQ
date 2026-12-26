"""Phase 10: grid calendar and the crew- and grid-aware wash planner."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest
from conftest_helpers import same_record

from turbineiq.plant.field_service import Crew, CrewRoster, Shift
from turbineiq.plant.grid import (
    LINE_OUTAGE,
    NO_OUTAGE,
    GridCalendar,
    GridWindow,
    grid_calendar,
)
from turbineiq.plant.simulator import GRID_TRIP, OFFLINE_WASH, PlantSimulator
from turbineiq.twin.advisor import Economics
from turbineiq.twin.planner import PlannerConfig, WashPlanner

UTC = timezone.utc
MONDAY = datetime(2026, 1, 5, tzinfo=UTC)  # a Monday
DAY_CREW = CrewRoster(crews=(Crew("day", Shift(7.0, 12.0)),))
NIGHT_AND_DAY = CrewRoster(crews=(Crew("day", Shift(7.0, 12.0)), Crew("night", Shift(19.0, 12.0))))


# -- grid calendar ---------------------------------------------------------------------------


def test_grid_calendar_is_seeded_and_drawn_from_its_own_stream():
    a = grid_calendar("tight_grid", 101, MONDAY, 365)
    assert a == grid_calendar("tight_grid", 101, MONDAY, 365)
    assert a != grid_calendar("tight_grid", 102, MONDAY, 365)
    assert grid_calendar("none", 101, MONDAY, 365) is None
    kinds = [(w.kind, w.planned) for w in a.windows]
    assert kinds.count((LINE_OUTAGE, True)) == 2
    assert kinds.count((LINE_OUTAGE, False)) == 2
    tight = [w for w in a.windows if w.kind == NO_OUTAGE]
    summer = sum(w.start.month in (6, 7, 8) for w in tight)
    assert summer > len(tight) - summer  # mostly in summer
    for w in a.windows:
        if w.kind == LINE_OUTAGE and w.planned:
            assert w.start.weekday() < 5 and w.start.hour == 8 and w.notice_h == 14 * 24
    with pytest.raises(ValueError):
        grid_calendar("nope", 1, MONDAY, 10)


def test_windows_are_only_known_from_their_notice():
    window = GridWindow(NO_OUTAGE, MONDAY + timedelta(days=1), MONDAY + timedelta(days=2), 24.0)
    calendar = GridCalendar((window,))
    wash_tuesday = MONDAY + timedelta(days=1, hours=8)
    assert not calendar.outage_allowed(wash_tuesday, 8.0)
    # Sunday: Tuesday's restriction is not announced yet.
    assert calendar.outage_allowed(wash_tuesday, 8.0, known_at=MONDAY - timedelta(hours=1))
    assert not calendar.outage_allowed(wash_tuesday, 8.0, known_at=MONDAY)
    assert calendar.outage_allowed(MONDAY + timedelta(hours=8), 8.0)


def test_simulator_refuses_a_wash_on_a_no_outage_day_and_opens_the_line_in_an_outage():
    tight = GridWindow(NO_OUTAGE, MONDAY, MONDAY + timedelta(days=1))
    line = GridWindow(LINE_OUTAGE, MONDAY + timedelta(days=1, hours=8), MONDAY + timedelta(days=1, hours=20))
    sim = PlantSimulator(start=MONDAY, step_minutes=240, grid_calendar=GridCalendar((tight, line)))
    result = sim.handle_command({"command": "offline_wash"})
    assert not result.accepted and result.reason.startswith("grid")
    assert "offline_wash" in sim.open_requests
    statuses, online = {}, {}
    for _ in range(12):  # to Tuesday 00:00 + 24 h
        telemetry, truth = sim.step()
        statuses[sim.time] = telemetry.status
        online[sim.time] = truth.online_fraction
        if sim.time == MONDAY + timedelta(days=1, hours=12):
            # In the line outage: a wash is allowed even though it is a grid trip.
            assert telemetry.status == GRID_TRIP
            assert sim.handle_command({"command": "offline_wash"}).accepted
    assert statuses[MONDAY + timedelta(days=1, hours=8)] == "running"
    assert statuses[MONDAY + timedelta(days=1, hours=16)] == OFFLINE_WASH
    # The wash ends at 20:00 with the line outage; the 2 h restart takes half of 20:00-24:00.
    assert statuses[MONDAY + timedelta(days=2)] == "running"
    assert online[MONDAY + timedelta(days=2)] == pytest.approx(0.5)
    assert online[MONDAY + timedelta(days=1, hours=8)] == 1.0


def test_an_empty_grid_calendar_changes_nothing():
    plain = PlantSimulator(start=MONDAY, step_minutes=240, seed=11)
    empty = PlantSimulator(start=MONDAY, step_minutes=240, seed=11, grid_calendar=GridCalendar())
    for _ in range(6):
        a, ta = plain.step()
        b, tb = empty.step()
        assert same_record(a.tags, b.tags) and same_record(ta.to_dict(), tb.to_dict())


# -- planner (with a stub loss model: the planner only needs margins) ------------------------


@dataclass(frozen=True)
class _Sens:
    margin_per_h: float


class _StubLosses:
    """Base load earns 900 USD/h, part load 300 USD/h (the stub ignores ambient)."""

    def __init__(self) -> None:
        self.economics = Economics()

    def sensitivity(self, ambient_c, ambient_bar, load_mw=None):
        return _Sens(900.0 if load_mw is None else 300.0)


def _planner(crews=None, grid=None, horizon_h=96.0) -> WashPlanner:
    planner = WashPlanner(_StubLosses(), PlannerConfig(horizon_h=horizon_h), crews=crews, grid=grid)
    # A daily cycle seen by the planner: part load for samples ending 00, 04, 08.
    for hour in range(0, 24, 4):
        tags = {"AMB_T": 20.0, "AMB_P": 1.0, "DWATT": 40.0, "IGV": 0.0}
        if hour in (0, 4, 8):
            tags.update(DWATT=30.0, IGV=10.0)
        planner.observe(MONDAY - timedelta(days=1) + timedelta(hours=hour), "running", tags)
    return planner


def test_forecast_is_persistence_by_hour_of_day():
    planner = _planner()
    assert planner.forecast(MONDAY + timedelta(hours=4))[2] == 30.0
    assert planner.forecast(MONDAY + timedelta(hours=12))[2] is None
    assert planner.margin_per_h(MONDAY + timedelta(hours=4)) == 300.0
    assert planner.margin_per_h(MONDAY + timedelta(hours=16)) == 900.0


def test_unconstrained_planner_waits_for_the_night_when_waiting_is_cheap():
    planner = _planner()
    now = MONDAY + timedelta(hours=8)
    plan = planner.plan(now, loss_rate=50.0, hours_since=30 * 24, loss_since=15_000.0)
    # 20:00 wash: both 4 h intervals at part load (2 x 4 x 300), against 7,200 USD by day.
    assert plan.start == MONDAY + timedelta(hours=20)
    assert plan.downtime_cost_usd == pytest.approx(2_400.0)
    assert plan.waiting_cost_usd == pytest.approx(50 * 12)
    assert plan.cost_usd == pytest.approx(600 + 2_400 + 15_000)


def test_replanning_later_keeps_the_same_slot():
    """No procrastination: as time passes the booked slot stays the cheapest, then starts."""

    planner = _planner(crews=DAY_CREW)
    first = planner.plan(MONDAY + timedelta(hours=20), loss_rate=50.0)
    for hours in range(24, 33, 4):
        again = planner.plan(MONDAY + timedelta(hours=hours), loss_rate=50.0)
        assert again.start == first.start
    assert first.start == MONDAY + timedelta(hours=32)


def test_planner_washes_now_when_fouling_is_dear():
    planner = _planner()
    now = MONDAY + timedelta(hours=8)
    plan = planner.plan(now, loss_rate=600.0)
    # Waiting 12 h for the night costs 7,200 USD of fouling and saves 4,800 of margin.
    assert plan.start == now


def test_day_crew_breaks_the_low_load_deadlock():
    """The day crew never works at night, so the planner books the next day slot."""

    planner = _planner(crews=DAY_CREW)
    now = MONDAY + timedelta(hours=20)  # due in the evening, at part load
    plan = planner.plan(now, loss_rate=50.0, hours_since=30 * 24, loss_since=15_000.0)
    assert plan is not None
    assert plan.start == MONDAY + timedelta(days=1, hours=8)  # Tuesday 08:00, 08:00-16:00 by day
    assert plan.slots_allowed >= 3  # Tuesday to Friday 08:00 within 96 h


def test_a_night_crew_lets_the_planner_use_part_load():
    planner = _planner(crews=NIGHT_AND_DAY)
    plan = planner.plan(MONDAY + timedelta(hours=8), loss_rate=50.0, hours_since=720.0, loss_since=15_000.0)
    assert plan.start == MONDAY + timedelta(hours=20)


def test_planner_books_a_known_line_outage_and_ignores_an_unannounced_one():
    outage = GridWindow(
        LINE_OUTAGE, MONDAY + timedelta(days=2, hours=8), MONDAY + timedelta(days=2, hours=20), 14 * 24
    )
    surprise = GridWindow(
        LINE_OUTAGE, MONDAY + timedelta(days=1, hours=8), MONDAY + timedelta(days=1, hours=20), 0.0, False
    )
    planner = _planner(crews=DAY_CREW, grid=GridCalendar((surprise, outage)))
    plan = planner.plan(MONDAY + timedelta(hours=12), loss_rate=50.0, hours_since=720.0, loss_since=15_000.0)
    assert plan.start == MONDAY + timedelta(days=2, hours=8)
    assert plan.in_line_outage and plan.downtime_cost_usd == 0.0


def test_planner_skips_announced_no_outage_days_and_falls_back_beyond_the_horizon():
    tight = GridWindow(NO_OUTAGE, MONDAY + timedelta(days=1), MONDAY + timedelta(days=4), 48.0)
    planner = _planner(crews=DAY_CREW, grid=GridCalendar((tight,)), horizon_h=48.0)
    plan = planner.plan(MONDAY + timedelta(hours=12), loss_rate=50.0, hours_since=720.0, loss_since=15_000.0)
    assert plan.beyond_horizon
    assert plan.start == MONDAY + timedelta(days=4, hours=8)  # Friday 08:00


@pytest.mark.parametrize("trip_h", [5, 9, 12, 48])
def test_in_an_unplanned_trip_only_the_first_step_is_free_whatever_its_real_length(trip_h):
    """Nobody knows when an unplanned trip ends, so the plan must not depend on it."""

    now = MONDAY + timedelta(hours=12)
    trip = GridWindow(LINE_OUTAGE, now - timedelta(hours=1), now + timedelta(hours=trip_h), 0.0, False)
    planner = _planner(grid=GridCalendar((trip,)))
    cost, overlap = planner.downtime_cost(now, now)
    assert overlap and cost == pytest.approx(4 * 900.0)  # only the second interval costs


def test_a_trip_that_is_over_or_has_not_shown_yet_is_not_free():
    now = MONDAY + timedelta(hours=12)
    over = GridWindow(LINE_OUTAGE, now - timedelta(hours=8), now - timedelta(hours=1), 0.0, False)
    starting = GridWindow(LINE_OUTAGE, now, now + timedelta(hours=6), 0.0, False)
    for window in (over, starting):
        cost, overlap = _planner(grid=GridCalendar((window,))).downtime_cost(now, now)
        assert not overlap and cost == pytest.approx(8 * 900.0)


def test_a_restart_after_a_trip_does_not_override_a_no_outage_day():
    tight = GridWindow(NO_OUTAGE, MONDAY, MONDAY + timedelta(days=1))
    trip = GridWindow(LINE_OUTAGE, MONDAY + timedelta(hours=1), MONDAY + timedelta(hours=5), 0.0, False)
    sim = PlantSimulator(start=MONDAY, step_minutes=240, grid_calendar=GridCalendar((tight, trip)))
    sim.step()
    assert sim.handle_command({"command": "offline_wash"}).accepted is True  # 04:00, line out
    sim = PlantSimulator(start=MONDAY, step_minutes=240, grid_calendar=GridCalendar((tight, trip)))
    sim.step()
    sim.step()  # 08:00: the line is back, the last sample still says grid_trip
    assert sim.status == GRID_TRIP
    assert not sim.handle_command({"command": "offline_wash"}).accepted


def test_gate5_uses_the_planner_only_under_constraints():
    """Short harness run: the planner is used only when a constraint applies."""

    from turbineiq.validation.gate5 import run_policy

    free = run_policy("calendar_30d", "constant", days=2, seed=101)
    assert not free.planner and free.grid is None
    twin = run_policy("twin", "constant", days=2, seed=101, crews="day_crew", grid="tight_grid")
    assert twin.planner and twin.grid == "tight_grid" and twin.crews == "day_crew"
    plain = run_policy("twin", "constant", days=2, seed=101)
    assert not plain.planner


def test_a_line_outage_overrides_a_no_outage_day():
    """The grid's own line work on a tight day: the unit is off anyway, so a wash is allowed."""

    tight = GridWindow(NO_OUTAGE, MONDAY, MONDAY + timedelta(days=1), 24.0)
    line = GridWindow(LINE_OUTAGE, MONDAY + timedelta(hours=8), MONDAY + timedelta(hours=20), 14 * 24)
    calendar = GridCalendar((tight, line))
    assert calendar.outage_allowed(MONDAY + timedelta(hours=8), 8.0)
    assert not calendar.outage_allowed(MONDAY + timedelta(hours=4), 8.0)
    planner = _planner(crews=DAY_CREW, grid=calendar)
    plan = planner.plan(MONDAY, loss_rate=50.0)
    assert plan.start == MONDAY + timedelta(hours=8) and plan.in_line_outage
    sim = PlantSimulator(start=MONDAY + timedelta(hours=4), step_minutes=240, grid_calendar=calendar)
    assert not sim.handle_command({"command": "offline_wash"}).accepted
    sim.step()  # 08:00
    assert sim.handle_command({"command": "offline_wash"}).accepted
