"""Training scenarios: format, events, session controls, debrief (phase 4a)."""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from turbineiq.plant.sensors import SensorModel
from turbineiq.training.debrief import compare, response_times, to_markdown
from turbineiq.training.engine import RunResult, ScenarioRun
from turbineiq.training.references import run_scripted
from turbineiq.training.scenario import (
    SCENARIO_DIR,
    DebriefSpec,
    Event,
    ScenarioError,
    load_all,
    load_scenario,
    parse_scenario,
)
from turbineiq.training.session import (
    ENDED,
    PAUSED,
    RUNNING_STATE,
    InstructorError,
    SessionServer,
    TrainingSession,
    instructor_topic,
    instructor_view_topic,
    play,
    training_topic,
)
from turbineiq.twin.advisor import FILTER, WASH

SCENARIOS = load_all()

MINIMAL = {
    "id": "tiny",
    "title": "Tiny",
    "teaching_point": "A point.",
    "briefing": "A briefing.",
    "start": datetime(2026, 4, 14, 6, tzinfo=timezone.utc),
    "seed": 3,
    "step_minutes": 30,
    "duration_h": 3,
    "speed": 240,
}


def short(scenario_id: str, hours: float = 3.0, **changes):
    """A scenario cut to a few hours, no hindsight search and no tail (fast)."""

    scenario = SCENARIOS[scenario_id]
    changes.setdefault("events", tuple(e for e in scenario.events if e.at_h < hours))
    return replace(
        scenario, duration_h=hours, debrief=DebriefSpec(search=None, tail_days=0), **changes
    )


# -- format -------------------------------------------------------------------------------------


def test_the_scenarios_load():
    assert set(SCENARIOS) == {
        "drifting-dp",
        "grid-disturbance",
        "leave-it-alone",
        "peak-prices",
        "sandstorm-warning",
        "wash-window",
    }
    for scenario in SCENARIOS.values():
        card = scenario.card()
        assert card["title"] and card["teaching_point"] and card["briefing"]
        assert card["placeholder_economics"] is True


def test_minimal_scenario_parses_with_defaults():
    scenario = parse_scenario(dict(MINIMAL))
    assert scenario.advisor == "hidden"
    assert scenario.events == ()
    assert scenario.hours_since_wash is None


@pytest.mark.parametrize(
    "change, message",
    [
        ({"colour": "red"}, "unknown scenario field"),
        ({"advisor": "maybe"}, "advisor must be"),
        ({"seed": -1}, "seed"),
        ({"start": datetime(2026, 1, 1)}, "time zone"),
        ({"id": "Bad Id"}, "lower-case"),
        ({"events": [{"kind": "earthquake", "at_h": 1}]}, "kind must be one of"),
        ({"events": [{"kind": "notice", "at_h": 1}]}, "text is required"),
        ({"events": [{"kind": "notice", "at_h": 9, "text": "x"}]}, "within the session"),
        (
            {"events": [{"kind": "dust_storm", "at_h": 1, "duration_h": 2, "multiplier": 0.5}]},
            "above 1",
        ),
        ({"events": [{"kind": "dispatch", "at_h": 1, "duration_h": 2, "mw": 90}]}, "mw must be"),
        (
            {"events": [{"kind": "sensor_fault", "at_h": 1, "tag": "NOPE", "mode": "drift"}]},
            "unknown tag",
        ),
        (
            {"events": [{"kind": "sensor_fault", "at_h": 1, "tag": "FILTER_DP", "mode": "drift"}]},
            "non-zero",
        ),
        (
            {"events": [{"kind": "notice", "at_h": 1, "text": "x", "mw": 30}]},
            "unknown notice event field",
        ),
        ({"initial": {"filter_dp_mbar": 40.0}}, "trip level"),
        ({"initial": {"fouling_flow": 0.02}}, "between -0.10 and 0"),
        ({"rates": {"dust_season": 1}}, "unknown rates field"),
        ({"debrief": {"search": "repaint"}}, "debrief.search"),
    ],
)
def test_bad_scenarios_are_refused(change, message):
    with pytest.raises(ScenarioError, match=message):
        parse_scenario({**MINIMAL, **change})


def test_duplicate_event_ids_are_refused():
    events = [{"id": "a", "kind": "notice", "at_h": 0, "text": "x"}] * 2
    with pytest.raises(ScenarioError, match="unique"):
        parse_scenario({**MINIMAL, "events": events})


def test_file_name_must_match_id(tmp_path: Path):
    text = (SCENARIO_DIR / "leave-it-alone.toml").read_text(encoding="utf-8")
    path = tmp_path / "other-name.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ScenarioError, match="must match the file name"):
        load_scenario(path)


def test_repeating_event_is_active_in_each_period():
    event = Event(
        id="night", kind="price_window", at_h=17, duration_h=8, every_h=24, multiplier=0.5
    )
    assert not event.active_at(16.5)
    assert event.active_at(17) and event.active_at(24.5)
    assert not event.active_at(25) and not event.active_at(40.5)
    assert event.active_at(41) and event.active_at(48.5)


def test_fingerprint_changes_with_events():
    s = SCENARIOS["sandstorm-warning"]
    moved = tuple(replace(e, at_h=2.0) if e.id == "storm" else e for e in s.events)
    assert s.fingerprint() == s.fingerprint(s.events)
    assert s.fingerprint() != s.fingerprint(moved)


# -- plant hooks --------------------------------------------------------------------------------


def _true_values() -> dict[str, float]:
    from turbineiq.plant.sensors import TAGS

    return {tag: 10.0 for tag in TAGS}


def test_sensor_drift_and_stuck_faults():
    sensors = SensorModel(seed=1)
    sensors.set_fault("FILTER_DP", "drift", 0.5)
    first = sensors.measure(_true_values())["FILTER_DP"]
    sensors.tick(10)
    later = sensors.measure(_true_values())["FILTER_DP"]
    assert later - first == pytest.approx(5.0, abs=1.0)

    sensors.set_fault("CTD", "stuck")
    held = sensors.measure(_true_values())["CTD"]
    sensors.tick(5)
    assert sensors.measure({**_true_values(), "CTD": 99.0})["CTD"] == held
    assert sensors.faults == ("CTD", "FILTER_DP")
    sensors.clear_fault("CTD")
    assert sensors.measure({**_true_values(), "CTD": 99.0})["CTD"] > 50
    with pytest.raises(ValueError):
        sensors.set_fault("NOPE", "drift", 1.0)
    with pytest.raises(ValueError):
        sensors.set_fault("CTD", "melt")


def test_a_fault_does_not_shift_other_tags_noise():
    clean, faulty = SensorModel(seed=4), SensorModel(seed=4)
    faulty.set_fault("FILTER_DP", "drift", 1.0)
    a, b = clean.measure(_true_values()), faulty.measure(_true_values())
    assert {k: v for k, v in a.items() if k != "FILTER_DP"} == {
        k: v for k, v in b.items() if k != "FILTER_DP"
    }


def test_dust_storm_loads_the_filters_faster():
    calm = ScenarioRun(short("sandstorm-warning", 2, events=()))
    storm_event = Event(id="s", kind="dust_storm", at_h=0, duration_h=2, multiplier=20)
    storm = ScenarioRun(short("sandstorm-warning", 2, events=(storm_event,)))
    while not calm.done:
        calm.step()
        storm.step()
    assert storm.sim.degradation.filter_dp_mbar > calm.sim.degradation.filter_dp_mbar + 0.05


def test_training_runs_only_on_training_assets():
    with pytest.raises(ValueError, match="TIQ-TRAIN-"):
        ScenarioRun(SCENARIOS["leave-it-alone"], asset_id="GT-01")
    with pytest.raises(ValueError, match="TIQ-TRAIN-"):
        TrainingSession(SCENARIOS["leave-it-alone"], "Ana", asset_id="GT-01")


def test_advisor_history_must_be_a_known_kind():
    from turbineiq.training.references import ShadowAdvisor

    shadow = ShadowAdvisor(SCENARIOS["wash-window"])
    with pytest.raises(ValueError):
        shadow.advisor.assume_history("repaint", datetime.now(timezone.utc))
    assert shadow.advisor._wash.assumed_since is not None


# -- session ------------------------------------------------------------------------------------


def test_session_controls_and_views():
    scenario = short("sandstorm-warning", 2)
    session = TrainingSession(scenario, "  Ana   K ")
    assert session.trainee == "Ana K"
    with pytest.raises(InstructorError):
        session.instructor({"action": "start"})
    session.start()
    with pytest.raises(InstructorError):
        session.start()

    session.step()
    session.step()  # past hour 1: the forecast notice is shown
    assert any(n["event"] == "forecast" for n in session.notices if "event" in n)

    entry = session.instructor({"action": "pause", "by": "Mo"})
    assert session.state == PAUSED and entry["by"] == "Mo"
    with pytest.raises(RuntimeError):
        session.step()
    with pytest.raises(InstructorError, match="already paused"):
        session.instructor({"action": "pause"})
    session.instructor({"action": "resume"})
    assert session.state == RUNNING_STATE

    session.instructor({"action": "speed", "speed": 960})
    assert session.speed == 960
    for bad in (0, "fast", True, 1e9):
        with pytest.raises(InstructorError):
            session.instructor({"action": "speed", "speed": bad})

    session.instructor({"action": "notice", "text": "Radio check."})
    assert session.notices[-1]["source"] == "instructor"
    with pytest.raises(InstructorError):
        session.instructor({"action": "notice", "text": "  "})
    with pytest.raises(InstructorError):
        session.instructor({"action": "explode"})

    ack = session.unit_command({"command": FILTER, "request_id": "r1"})
    assert ack["accepted"] and ack["request_id"] == "r1"
    again = session.unit_command({"command": FILTER})
    assert not again["accepted"] and "offline" in again["reason"]
    assert session.run.ledger.filter_changes == 1

    view = session.trainee_view()
    assert view["trainee"] == "Ana K" and view["simulator_only"] is True
    assert "advice" not in view  # hidden by default
    assert "truth" not in view
    shown = TrainingSession(replace(scenario, advisor="shown"), "Ana")
    assert "advice" in shown.trainee_view()

    inst = session.instructor_view()
    assert inst["truth"]["filter_dp_mbar"] > 0
    assert [a["command"] for a in inst["actions"]] == [FILTER, FILTER]

    session.instructor({"action": "end"})
    assert session.state == ENDED
    with pytest.raises(InstructorError, match="ended"):
        session.instructor({"action": "pause"})
    assert not session.unit_command({"command": WASH})["accepted"]


def test_instructor_can_bring_an_event_forward():
    scenario = replace(
        short("sandstorm-warning", 2),
        events=(
            Event(
                id="storm", kind="dust_storm", at_h=1.5, duration_h=1, multiplier=10, text="Dust!"
            ),
        ),
    )
    session = TrainingSession(scenario, "Ana")
    session.start()
    session.step()
    session.instructor({"action": "inject", "event": "storm", "by": "Mo"})
    assert session.notices[-1]["text"] == "Dust!"
    assert not session.standard
    assert session.run.injected == [{"event": "storm", "at_h": 0.5, "by": "Mo"}]
    with pytest.raises(InstructorError, match="already started"):
        session.instructor({"action": "inject", "event": "storm"})
    with pytest.raises(InstructorError, match="no event"):
        session.instructor({"action": "inject", "event": "flood"})
    session.step()
    assert session.run.sim.environment_multiplier == 10


def test_play_writes_a_debrief_and_caches_references(tmp_path: Path):
    scenario = short("sandstorm-warning", 1.5)
    cache, out = tmp_path / "cache", tmp_path / "sessions"
    debrief = play(scenario, [(0.5, {"command": FILTER})], cache_dir=cache, out_dir=out, workers=1)
    assert set(debrief["runs"]) == {"trainee", "do_nothing", "advisor"}
    assert debrief["runs"]["trainee"]["session"]["filter_changes"] == 1
    assert debrief["delta_usd"]["do_nothing"] == pytest.approx(
        debrief["runs"]["trainee"]["total_usd"] - debrief["runs"]["do_nothing"]["total_usd"]
    )
    assert debrief["placeholder_economics"] is True
    assert (out / "headless-sandstorm-warning" / "debrief.md").read_text().startswith("# Debrief")
    json.loads((out / "headless-sandstorm-warning" / "debrief.json").read_text())
    assert len(list(cache.glob("*.json"))) == 1
    # A second play reuses the cached references.
    stamp = next(cache.glob("*.json")).stat().st_mtime
    play(scenario, [], cache_dir=cache, out_dir=None, workers=1)
    assert next(cache.glob("*.json")).stat().st_mtime == stamp


# -- debrief ----------------------------------------------------------------------------------


def _result(label: str, total: float, actions=()) -> RunResult:
    ledger = {
        "net_usd": total,
        "margin_usd": total,
        "direct_usd": 0,
        "energy_mwh": 0,
        "fuel_gj": 0,
        "offline_h": 0,
        "trips": 0,
        "washes": 0,
        "filter_changes": 0,
    }
    return RunResult(label=label, session=ledger, tail=None, total_usd=total, actions=list(actions))


def test_compare_prices_the_trainee_against_each_reference():
    scenario = SCENARIOS["peak-prices"]
    action = {
        "at_h": 12.0,
        "time": "t",
        "command": WASH,
        "mw": None,
        "accepted": True,
        "reason": "",
        "source": "trainee",
    }
    refused = {**action, "at_h": 13.0, "accepted": False, "reason": "unit already offline"}
    debrief = compare(
        scenario,
        _result("trainee", 1_000_000, [action, refused]),
        {"advisor": _result("advisor", 990_000), "do_nothing": _result("do_nothing", 950_000)},
        notices=[{"at_h": 1.0, "text": "Market desk", "source": "scenario"}],
    )
    assert debrief["delta_usd"] == {"advisor": 10_000, "do_nothing": 50_000}
    assert "ahead of the twin's advisor" in debrief["verdict"]
    assert debrief["refused"] == [refused]
    assert debrief["responses"][0]["next_action_h"] == 11.0
    md = to_markdown(debrief)
    assert "| You |" in md and "+10,000 USD" in md and "refused: unit already offline" in md


def test_response_times_with_no_action_after_a_notice():
    out = response_times([{"at_h": 5.0, "text": "x"}], [{"at_h": 1.0, "command": WASH}])
    assert out[0]["next_action_h"] is None


# -- on the bus -----------------------------------------------------------------------------


class FakeClient:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict, bool]] = []

    def is_connected(self) -> bool:
        return True

    def subscribe(self, topics) -> None:
        pass

    def publish(self, topic, payload, qos=0, retain=False):
        self.sent.append((topic, json.loads(payload), retain))

    def last(self, topic: str) -> dict:
        return [body for t, body, _ in self.sent if t == topic][-1]

    def reply(self) -> dict:
        return [body for _, body, _ in self.sent if body.get("type") == "reply"][-1]


def test_session_server_controls(tmp_path: Path):
    client = FakeClient()
    server = SessionServer(client, out_dir=tmp_path)
    asset = server.asset_id
    command = f"turbineiq/{asset}/commands"

    server.handle(command, json.dumps({"command": WASH}).encode())
    assert (
        client.last(f"turbineiq/{asset}/commands/ack")["reason"] == "no training session is running"
    )

    server.handle(
        instructor_topic(asset), json.dumps({"action": "pause", "request_id": "a"}).encode()
    )
    reply = client.reply()
    assert reply == {
        "type": "reply",
        "request_id": "a",
        "ok": False,
        "error": "no training session",
    }

    start = {"action": "start", "scenario": "nope", "trainee": "Ana", "request_id": "b"}
    server.handle(instructor_topic(asset), json.dumps(start).encode())
    assert "no scenario" in client.reply()["error"]

    start["scenario"] = "leave-it-alone"
    server.handle(instructor_topic(asset), json.dumps(start).encode())
    assert server.session is not None and server.session.state == RUNNING_STATE
    view = client.last(training_topic(asset))
    assert view["scenario"]["id"] == "leave-it-alone" and view["trainee"] == "Ana"

    server.handle(instructor_topic(asset), json.dumps(start).encode())
    assert client.last(instructor_view_topic(asset))["type"] == "instructor"
    assert "already running" in client.reply()["error"]

    server.handle(command, b"not json")
    assert client.last(f"turbineiq/{asset}/commands/ack")["accepted"] is False
    server.handle(command, json.dumps({"command": "base_load"}).encode())
    assert client.last(f"turbineiq/{asset}/commands/ack")["accepted"] is True

    no_name = {"action": "start", "scenario": "leave-it-alone", "request_id": "c"}
    server.session.state = ENDED
    server.handle(instructor_topic(asset), json.dumps(no_name).encode())
    assert "name is required" in client.reply()["error"]


def test_a_debrief_that_fails_is_reported_once_and_the_runner_carries_on(tmp_path: Path):
    client = FakeClient()
    server = SessionServer(client, out_dir=tmp_path)
    asset = server.asset_id
    start = {"action": "start", "scenario": "leave-it-alone", "trainee": "Ana", "speed": 100_000}
    server.handle(instructor_topic(asset), json.dumps(start).encode())
    server.handle(instructor_topic(asset), json.dumps({"action": "end", "by": "Mo"}).encode())
    assert client.last(training_topic(asset))["debrief"] == "pending"

    tries = []

    def fail(**_kwargs):
        tries.append(1)
        raise OSError("disk full")

    server.session.finish = fail
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_s": 0.005})
    thread.start()
    time.sleep(0.2)
    assert len(tries) == 1
    assert client.last(training_topic(asset))["debrief"] == "failed"
    assert client.last(instructor_view_topic(asset))["debrief_error"] == "OSError: disk full"
    server.inbox.put((instructor_topic(asset), json.dumps({**start, "request_id": "n"}).encode()))
    deadline = time.monotonic() + 30
    while server.session.trainee and server.session.state == ENDED and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.session.state == RUNNING_STATE and client.reply()["ok"]
    server.stop.set()
    thread.join(30)


def test_ending_early_shortens_the_references_too(tmp_path: Path):
    """Against full-length references every hour not played would count as money lost."""

    scenario = replace(SCENARIOS["leave-it-alone"], debrief=DebriefSpec(search=None, tail_days=1))
    session = TrainingSession(scenario, "Ana", session_id="early")
    session.start()
    for _ in range(6):
        session.step()
    session.instructor({"action": "end", "by": "Mo"})
    debrief = session.finish(cache_dir=tmp_path, out_dir=None, workers=1)
    played = 6 * scenario.step_minutes / 60
    assert debrief["ended_early_h"] == played < scenario.duration_h
    assert debrief["delta_usd"]["do_nothing"] == 0  # the trainee did nothing either
    assert f"after {played:g} of {scenario.duration_h:g} h" in to_markdown(debrief)


def test_session_server_refuses_a_live_asset():
    with pytest.raises(ValueError, match="TIQ-TRAIN-"):
        SessionServer(FakeClient(), asset_id="GT-01")


# -- acceptance (slow): a good set of decisions beats a poor one in every scenario ---------------

GOOD_AND_POOR = {
    # Change before the storm, or ride it out and trip.
    "sandstorm-warning": ([(6.0, {"command": FILTER})], []),
    # Wash overnight at half price, or in the afternoon into the evening peak.
    "wash-window": ([(17.0, {"command": WASH})], [(9.0, {"command": WASH})]),
    # Wash before the peak, or during it.
    "peak-prices": ([(12.0, {"command": WASH})], [(80.0, {"command": WASH})]),
    # Leave a clean unit alone, or wash it anyway.
    "leave-it-alone": ([], [(6.0, {"command": WASH})]),
    # Cross-check the drifting transmitter, or change good filters on its word.
    "drifting-dp": ([], [(30.0, {"command": FILTER})]),
    # Wash while the line is out anyway, or take the unit off a healthy grid to wash.
    "grid-disturbance": ([(25.0, {"command": WASH})], [(2.0, {"command": WASH})]),
}


@pytest.mark.skipif(
    os.environ.get("TURBINEIQ_SLOW") != "1", reason="slow (minutes): set TURBINEIQ_SLOW=1"
)
@pytest.mark.parametrize("scenario_id", sorted(GOOD_AND_POOR))
def test_good_decisions_beat_poor_ones(scenario_id):
    good, poor = GOOD_AND_POOR[scenario_id]
    scenario = SCENARIOS[scenario_id]
    good_run = run_scripted(scenario, good, "good")
    poor_run = run_scripted(scenario, poor, "poor")
    assert good_run.total_usd > poor_run.total_usd, (good_run.total_usd, poor_run.total_usd)


def test_clock_reports_the_end():
    run = ScenarioRun(short("leave-it-alone", 1))
    end = datetime.fromisoformat(run.clock()["end"])
    assert end - run.scenario.start == timedelta(hours=1)
