from dataclasses import asdict
from datetime import datetime, timedelta, timezone

import pytest
from conftest_helpers import same_record

from turbineiq.plant.field_service import (
    APPROVED,
    CANCELLED,
    DONE,
    DRAFT,
    IN_PROGRESS,
    Crew,
    CrewRoster,
    LogEntry,
    MaintenanceLog,
    Shift,
    WorkOrder,
    roster,
)
from turbineiq.plant.simulator import PlantSimulator

UTC = timezone.utc
MONDAY = datetime(2026, 1, 5, tzinfo=UTC)  # 2026-01-05 is a Monday


def _day_crew(absence: float = 0.0, seed: int = 7) -> CrewRoster:
    return CrewRoster(crews=(Crew("crew A", Shift(7.0, 12.0), absence),), seed=seed)


def test_unlimited_roster_is_always_free():
    crews = CrewRoster.unlimited()
    assert crews.is_unlimited
    assert crews.free_crew(MONDAY + timedelta(hours=3), 8.0) == "unlimited"
    crews.book("unlimited", MONDAY, 8.0, "offline_wash")
    assert crews.bookings == []  # nothing to keep track of
    assert crews.free_crew(MONDAY, 8.0) == "unlimited"


def test_a_job_must_fit_inside_a_working_shift():
    crews = _day_crew()
    assert crews.free_crew(MONDAY + timedelta(hours=8), 8.0) == "crew A"  # 08:00-16:00
    assert crews.free_crew(MONDAY + timedelta(hours=11), 8.0) == "crew A"  # ends at 19:00
    assert crews.free_crew(MONDAY + timedelta(hours=12), 8.0) is None  # would end at 20:00
    assert crews.free_crew(MONDAY + timedelta(hours=6), 4.0) is None  # before the shift
    saturday = MONDAY + timedelta(days=5, hours=8)
    assert crews.free_crew(saturday, 4.0) is None
    # The next start after Saturday morning is Monday 07:00.
    assert crews.next_start(saturday, 8.0) == MONDAY + timedelta(days=7, hours=7)


def test_a_booked_crew_is_not_free_for_an_overlapping_job():
    crews = _day_crew()
    crews.book("crew A", MONDAY + timedelta(hours=7), 8.0, "offline_wash")
    assert crews.free_crew(MONDAY + timedelta(hours=8), 4.0) is None
    assert crews.free_crew(MONDAY + timedelta(hours=15), 4.0) == "crew A"  # 15:00-19:00


def test_a_night_shift_crosses_midnight():
    crews = CrewRoster(crews=(Crew("night", Shift(19.0, 12.0, weekdays=(0,))),))
    assert crews.free_crew(MONDAY + timedelta(hours=22), 8.0) == "night"  # Monday 22:00 to Tuesday 06:00
    assert crews.free_crew(MONDAY + timedelta(days=1, hours=1), 4.0) == "night"
    assert crews.free_crew(MONDAY + timedelta(days=1, hours=22), 4.0) is None  # not worked Tuesday


def test_absences_are_seeded_per_day_and_do_not_depend_on_query_order():
    days = [MONDAY + timedelta(days=d, hours=8) for d in range(0, 70) if (MONDAY + timedelta(days=d)).weekday() < 5]
    forward = [_day_crew(0.5).free_crew(t, 4.0) for t in days]
    backward = [_day_crew(0.5).free_crew(t, 4.0) for t in reversed(days)][::-1]
    assert forward == backward
    absent = sum(crew is None for crew in forward)
    assert 0.3 < absent / len(days) < 0.7
    assert forward != [_day_crew(0.5, seed=8).free_crew(t, 4.0) for t in days]


def test_named_rosters():
    assert roster("unlimited").is_unlimited
    assert roster("day_crew").crews[0].absence_probability == 0.1
    with pytest.raises(ValueError, match="unknown crew roster"):
        roster("night_owls")


def test_work_order_states():
    class Rec:
        kind, time, justification = "offline_wash", MONDAY, "fouling costs 300 USD/h"

    order = WorkOrder.from_recommendation(Rec(), 7)
    assert (order.id, order.state, order.kind) == ("WO-0007", DRAFT, "offline_wash")
    with pytest.raises(ValueError):
        order.command()  # a draft sends nothing
    with pytest.raises(ValueError):
        order.move(DONE)
    approved = order.move(APPROVED)
    assert approved.command() == {"command": "offline_wash", "request_id": "WO-0007"}
    finished = approved.move(IN_PROGRESS, crew="crew A").move(DONE)
    assert finished.crew == "crew A" and finished.state == DONE
    assert order.move(CANCELLED).state == CANCELLED


def test_log_round_trip_is_synthetic(tmp_path):
    log = MaintenanceLog(
        [
            LogEntry(
                "offline_wash",
                MONDAY + timedelta(hours=8),
                "crew A",
                requested_at=MONDAY,
                finished_at=MONDAY + timedelta(hours=16),
                before={"DWATT": 40.1},
                after={"DWATT": 41.0},
                effectiveness=0.8,
            )
        ]
    )
    path = tmp_path / "log.jsonl"
    log.save(path)
    text = path.read_text()
    assert '"synthetic": true' in text and '"waited_h": 8.0' in text
    again = MaintenanceLog.load(path)
    assert asdict(again.entries[0]) == asdict(log.entries[0])
    assert again.entries[0].waited_h == 8.0


# -- in the simulator ---------------------------------------------------------------------


def _sim(crews=None, start=MONDAY) -> PlantSimulator:
    return PlantSimulator(start=start, step_minutes=240, crews=crews)


def test_simulator_refuses_a_wash_with_no_crew_and_logs_the_wait():
    sim = _sim(_day_crew())  # Monday 00:00
    sim.step()  # 04:00
    refused = sim.handle_command({"command": "offline_wash"})
    assert not refused.accepted
    assert "no crew free" in refused.reason and "2026-01-05T07:00" in refused.reason
    assert sim.status == "running"
    sim.step()  # 08:00
    accepted = sim.handle_command({"command": "offline_wash", "request_id": "WO-0001"})
    assert accepted.accepted
    entry = sim.maintenance_log.entries[-1]
    assert (entry.crew, entry.work_order, entry.cause) == ("crew A", "WO-0001", "planned")
    assert entry.requested_at == MONDAY + timedelta(hours=4)
    assert entry.waited_h == 4.0
    assert entry.before["DWATT"] > 30 and "heat_rate_kj_kwh" in entry.before
    assert entry.finished_at is None
    for _ in range(3):
        sim.step()  # 12:00 and 16:00 offline, 20:00 back on line
    assert entry.finished_at == MONDAY + timedelta(hours=20)
    assert entry.after["DWATT"] > 30
    # The crew is booked until 16:00, so a filter change cannot start at 12:00 the same day.
    assert sim.crews.free_crew(MONDAY + timedelta(hours=12), 4.0) is None


def test_unlimited_crews_change_nothing():
    plain, unlimited = _sim(), _sim(CrewRoster.unlimited())
    for step in range(6):
        if step == 2:
            assert plain.handle_command({"command": "offline_wash"}).accepted
            assert unlimited.handle_command({"command": "offline_wash"}).accepted
        a, b = plain.step(), unlimited.step()
        assert same_record(a[0].to_message(), b[0].to_message())
        assert same_record(a[1].to_dict(), b[1].to_dict())
    assert plain.maintenance_log.entries[0].crew == "unlimited"


def test_a_filter_trip_is_logged_as_a_call_out():
    sim = _sim(_day_crew(), start=MONDAY + timedelta(days=5))  # Saturday: no crew on shift
    sim.step()
    assert not sim.handle_command({"command": "filter_change"}).accepted
    sim.degradation = type(sim.degradation)(**{**asdict(sim.degradation), "filter_dp_mbar": 60.0})
    sim.step()
    assert sim.status == "filter_trip"
    entry = sim.maintenance_log.entries[-1]
    assert (entry.kind, entry.cause, entry.crew) == ("filter_change", "trip", "call-out")
    assert entry.waited_h == 4.0  # asked for at the first refused request, 4 h before the trip


# -- feeding the advisor ------------------------------------------------------------------


def test_the_log_feeds_the_advisors_history():
    from turbineiq.engineering.offdesign import Ge6b03OffDesign
    from turbineiq.twin.advisor import FILTER, WASH, AdvisorConfig, Economics, LossModel, MaintenanceAdvisor

    entries = [
        LogEntry(WASH, MONDAY, "crew A", effectiveness=0.5),
        LogEntry(FILTER, MONDAY + timedelta(days=3), "crew A"),
        LogEntry(WASH, MONDAY + timedelta(days=30), "crew A", effectiveness=0.7),
    ]
    advisor = MaintenanceAdvisor(LossModel(Ge6b03OffDesign(), Economics()), AdvisorConfig())
    advisor.load_history(entries)
    assert advisor._wash.assumed_since == MONDAY + timedelta(days=30)
    assert advisor._filter.assumed_since == MONDAY + timedelta(days=3)
    # Learned in order from the 0.9 first guess at rate 0.5: 0.9 -> 0.7 -> 0.7.
    assert advisor.effectiveness == pytest.approx(0.7)


def test_gate5_calendar_wash_moves_to_the_next_crew_slot():
    from turbineiq.validation.gate5 import run_policy

    # The first 30-day calendar wash falls due on day 30, Saturday 31 January 2026 at 00:00.
    # The day crew works Monday to Friday, so it moves to Monday 2 February at 08:00 (the 4 h
    # steps never land on 07:00): 56 h later, 14 refused requests.
    plain = run_policy("calendar_30d", "constant", days=33, seed=101)
    crewed = run_policy("calendar_30d", "constant", days=33, seed=101, crews="day_crew")
    assert plain.wash_days == [30] and plain.crew_refusals == 0 and plain.max_wash_wait_h == 0
    assert crewed.wash_days == [32] and crewed.crew_refusals == 14 and crewed.max_wash_wait_h == 56.0


def test_open_requests_show_a_job_still_waiting():
    sim = _sim(_day_crew(), start=MONDAY + timedelta(days=5))  # Saturday
    assert not sim.handle_command({"command": "offline_wash"}).accepted
    assert sim.open_requests == {"offline_wash": MONDAY + timedelta(days=5)}
    assert sim.maintenance_log.entries == []


def test_day_and_night_crew_covers_weeknights():
    from datetime import datetime, timezone

    from turbineiq.plant.field_service import roster

    crews = roster("day_and_night_crew", seed=7)
    tuesday_night = datetime(2026, 1, 6, 22, tzinfo=timezone.utc)
    day_only = roster("day_crew", seed=7)
    assert day_only.free_crew(tuesday_night, 8.0) is None
    # The night crew may be drawn absent on a given night; some weeknight in a month is free.
    nights = [tuesday_night.replace(day=d) for d in range(6, 31) if tuesday_night.replace(day=d).weekday() < 5]
    assert any(crews.free_crew(n, 8.0) is not None for n in nights)
