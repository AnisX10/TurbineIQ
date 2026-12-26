"""Synthetic switchyard and grid (plant.grid): tags, droop, line trips, grid events (phase 8a)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from turbineiq.plant import grid as grid_module
from turbineiq.plant.grid import (
    DEADBAND_HZ,
    DROOP,
    DROOP_RATED_MW,
    GRID_TAGS,
    HV_NOMINAL_KV,
    NOMINAL_HZ,
    RESTART_H,
    WANDER_LIMIT_HZ,
    XFMR_NO_LOAD_LOSS_MW,
    GridModel,
    droop_mw,
)
from turbineiq.plant.sensors import AUX_TAGS, STATE_TAGS, TAGS, SensorModel
from turbineiq.plant.simulator import GRID_TRIP, OFFLINE_WASH, RUNNING, PlantSimulator
from turbineiq.training.engine import ScenarioRun
from turbineiq.training.scenario import (
    GRID_EVENT_KINDS,
    ScenarioError,
    load_all,
    parse_scenario,
)

START = datetime(2026, 3, 10, 6, tzinfo=timezone.utc)
MINIMAL = {
    "id": "tiny-grid",
    "title": "Tiny grid",
    "teaching_point": "A point.",
    "briefing": "A briefing.",
    "start": START,
    "seed": 3,
    "step_minutes": 30,
    "duration_h": 6,
    "speed": 240,
}


# -- the model on its own ---------------------------------------------------------------------


def test_droop_is_zero_inside_the_deadband_and_proportional_beyond_it():
    assert droop_mw(0.0) == 0.0
    assert droop_mw(DEADBAND_HZ) == 0.0
    assert droop_mw(-DEADBAND_HZ) == 0.0
    beyond = 0.25
    expected = beyond / NOMINAL_HZ / DROOP * DROOP_RATED_MW
    assert droop_mw(DEADBAND_HZ + beyond) == pytest.approx(-expected)
    assert droop_mw(-(DEADBAND_HZ + beyond)) == pytest.approx(expected)
    # No step at the edge of the deadband.
    assert abs(droop_mw(DEADBAND_HZ + 1e-6)) < 1e-3


def test_normal_wander_stays_inside_the_deadband():
    model = GridModel(seed=4)
    for _ in range(5000):
        model.advance(0.25)
        assert abs(model.frequency_hz - NOMINAL_HZ) <= WANDER_LIMIT_HZ + 1e-12
        assert model.droop_mw() == 0.0
    assert WANDER_LIMIT_HZ < DEADBAND_HZ


def test_export_is_output_less_transformer_losses():
    model = GridModel()
    low = model.tags(1.0, 25.0, 20.0)
    high = GridModel().tags(1.0, 25.0, 42.0)
    assert 0 < 20.0 - low["EXPORT_MW"] < 42.0 - high["EXPORT_MW"] < 1.0
    assert high["EXPORT_MVAR"] > low["EXPORT_MVAR"] > 0
    assert high["XFMR_OIL_T"] > low["XFMR_OIL_T"] > 25.0
    assert high["GEN_BKR"] == high["LINE_BKR"] == 1.0
    assert high["HV_BUS_KV"] == pytest.approx(HV_NOMINAL_KV, rel=0.01)
    assert high["GRID_FREQ"] == pytest.approx(NOMINAL_HZ)


def test_offline_unit_imports_no_load_losses_and_a_dead_bus_reads_zero():
    model = GridModel()
    off = model.tags(1.0, 25.0, None)
    assert off["GEN_BKR"] == 0.0 and off["LINE_BKR"] == 1.0
    assert off["EXPORT_MW"] == pytest.approx(-XFMR_NO_LOAD_LOSS_MW)
    model.line_open = True
    dead = model.tags(1.0, 25.0, 40.0)  # the line is out: nothing reaches the bus
    assert dead["GEN_BKR"] == dead["LINE_BKR"] == 0.0
    assert dead["EXPORT_MW"] == dead["HV_BUS_KV"] == 0.0
    assert "GRID_FREQ" not in dead
    later = model.tags(30.0, 25.0, None)
    assert later["XFMR_OIL_T"] == pytest.approx(25.0, abs=0.1)


def test_voltage_sag_raises_reactive_output_within_the_rating():
    calm, sag = GridModel(), GridModel(voltage_depth_pu=0.12)
    assert sag.generator_mvar(40.0) > calm.generator_mvar(40.0)
    assert sag.power_factor(40.0) < calm.power_factor(40.0) == pytest.approx(0.9)
    deep = GridModel(voltage_depth_pu=0.5)
    assert 40.0**2 + deep.generator_mvar(40.0) ** 2 <= grid_module.GEN_RATED_MVA**2 + 1e-6
    assert sag.tags(1.0, 25.0, 40.0)["HV_BUS_KV"] == pytest.approx(0.88 * HV_NOMINAL_KV, rel=0.01)


def test_grid_tags_are_synthetic_and_have_their_own_noise_stream():
    assert set(GRID_TAGS) <= set(TAGS)
    for tag in GRID_TAGS:
        assert "(synthetic)" in TAGS[tag].description
    main = {tag: 10.0 for tag in TAGS if tag not in AUX_TAGS and tag not in GRID_TAGS}
    everything = {tag: 10.0 for tag in TAGS}
    plain, extended = SensorModel(seed=9), SensorModel(seed=9)
    for _ in range(5):
        a = plain.measure_subset(main)
        b = extended.measure_subset({**everything, "GEN_BKR": 1.0, "LINE_BKR": 0.0})
        assert {k: b[k] for k in a} == a
        assert b["GEN_BKR"] == 1.0 and b["LINE_BKR"] == 0.0  # states are read exactly
        plain.tick(1.0)
        extended.tick(1.0)
    assert STATE_TAGS <= set(GRID_TAGS)


# -- the unit's response ----------------------------------------------------------------------


def _sim(**changes) -> PlantSimulator:
    return PlantSimulator(start=START, step_minutes=30, seed=5, **changes)


def test_without_events_the_unit_never_responds_to_the_grid():
    sim = _sim()
    for _ in range(12):
        telemetry, truth = sim.step()
        assert telemetry.status == RUNNING
        assert truth.mode == "base_load"
        assert set(GRID_TAGS) <= set(telemetry.tags)


def test_high_frequency_lowers_output_by_the_droop():
    calm, high = _sim(), _sim()
    high.grid.frequency_offset_hz = 0.3
    _, before = calm.step()
    _, after = high.step()
    drop = before.true_tags["DWATT"] - after.true_tags["DWATT"]
    expected = -droop_mw(high.grid.frequency_hz - NOMINAL_HZ)
    assert drop == pytest.approx(expected, rel=0.01)
    assert after.true_tags["GRID_FREQ"] == pytest.approx(50.3, abs=0.03)


def test_a_dip_adds_output_only_where_there_is_headroom():
    base_calm, base_dip = _sim(), _sim()
    base_dip.grid.frequency_offset_hz = -0.4
    # Two solves of the same state can differ in the last digits (linear algebra library rounding).
    calm_mw = base_calm.step()[1].true_tags["DWATT"]
    assert base_dip.step()[1].true_tags["DWATT"] == pytest.approx(calm_mw, rel=1e-9)

    part_calm, part_dip = _sim(), _sim()
    for sim in (part_calm, part_dip):
        sim.handle_command({"command": "load_setpoint", "mw": 30})
    part_dip.grid.frequency_offset_hz = -0.4
    rise = part_dip.step()[1].true_tags["DWATT"] - part_calm.step()[1].true_tags["DWATT"]
    assert rise == pytest.approx(droop_mw(part_dip.grid.frequency_hz - NOMINAL_HZ), rel=0.01)
    assert rise > 5.0


def test_line_trip_takes_the_unit_off_until_the_line_is_back_plus_restart():
    sim = _sim()
    sim.step()
    sim.grid.line_open = True
    statuses = []
    for _ in range(6):  # 3 h with the line out
        telemetry, truth = sim.step()
        statuses.append(telemetry.status)
        assert truth.true_tags["GEN_BKR"] == truth.true_tags["LINE_BKR"] == 0.0
        assert "DWATT" not in telemetry.tags
    assert statuses == [GRID_TRIP] * 6
    sim.grid.line_open = False
    back = []
    for _ in range(int(RESTART_H * 2) + 1):
        telemetry, truth = sim.step()
        back.append(telemetry.status)
    # The bus is live again at once; the unit is back after the restart.
    assert back[:-1] == [GRID_TRIP] * int(RESTART_H * 2)
    assert back[-1] == RUNNING
    assert truth.true_tags["GEN_BKR"] == 1.0


def test_a_wash_is_allowed_during_a_line_outage():
    sim = _sim()
    sim.step()
    sim.grid.line_open = True
    sim.step()
    assert sim.status == GRID_TRIP
    result = sim.handle_command({"command": "offline_wash"})
    assert result.accepted
    assert sim.status == OFFLINE_WASH
    assert not sim.handle_command({"command": "filter_change"}).accepted
    for _ in range(16):  # the 8 h wash, line still out
        sim.step()
    assert sim.step()[0].status == GRID_TRIP  # wash over, the line is still out


@pytest.mark.parametrize("wash_after_h, off_h", [(3.5, 14.0), (4.0, 14.0), (4.5, 14.0), (8.0, 16.0)])
def test_a_wash_does_not_skip_the_restart(wash_after_h, off_h):
    """Line out for 12 h: back at the later of the wash's end and the line's return plus 2 h."""

    sim = _sim()
    sim.step()
    off = 0.0
    for k in range(40):
        sim.grid.line_open = k < 24
        if k == wash_after_h * 2:
            assert sim.handle_command({"command": "offline_wash"}).accepted
        _, truth = sim.step()
        off += 0.0 if truth.status == RUNNING else 0.5
    assert off == pytest.approx(off_h)


@pytest.mark.parametrize("wash", [False, True])
def test_a_second_outage_during_the_restart_starts_the_restart_again(wash):
    """Line out 0-2 h, back for 1 h (restart not done), out again 3-5 h: back at 7 h."""

    sim = _sim()
    sim.step()
    statuses = []
    for k in range(20):
        sim.grid.line_open = k < 4 or 6 <= k < 10
        if wash and k == 1:  # 0.5 h into the first outage: the 8 h wash outlasts both
            assert sim.handle_command({"command": "offline_wash"}).accepted
        _, truth = sim.step()
        statuses.append(truth.status)
        assert truth.online_fraction == 1.0
    first_running = statuses.index(RUNNING) * 0.5
    assert first_running == (8.5 if wash else 5.0 + RESTART_H)
    assert set(statuses[: statuses.index(RUNNING)]) == ({GRID_TRIP, OFFLINE_WASH} if wash else {GRID_TRIP})


def test_an_outage_right_after_the_restart_is_a_new_trip():
    sim = _sim()
    sim.step()
    statuses = []
    for k in range(16):
        sim.grid.line_open = k < 2 or 7 <= k < 9  # restart done at 3 h, second outage at 3.5 h
        statuses.append(sim.step()[1].status)
    assert statuses == [GRID_TRIP] * 6 + [RUNNING] + [GRID_TRIP] * 6 + [RUNNING] * 3


def test_droop_acts_on_what_the_unit_can_make():
    """A set point above today's base load must not hide the governor's response."""

    calm, high = _sim(), _sim()
    high.grid.frequency_offset_hz = 0.3
    for sim in (calm, high):
        sim.ambient_offset_k = 20.0
        sim.handle_command({"command": "load_setpoint", "mw": 48.0})
    drop = high.step()[1].true_tags["DWATT"] - calm.step()[1].true_tags["DWATT"]
    assert drop == pytest.approx(droop_mw(high.grid.frequency_hz - NOMINAL_HZ), rel=0.02)


def test_generator_power_factor_and_mvar_agree_in_cold_weather():
    sim = _sim()
    sim.ambient_offset_k = -25.0
    tags = sim.step()[1].true_tags
    assert tags["DWATT"] / 0.9 > grid_module.GEN_RATED_MVA
    assert tags["GEN_PF"] == pytest.approx(sim.grid.power_factor(tags["DWATT"]))
    assert tags["GEN_PF"] > 0.9


# -- training scenarios ------------------------------------------------------------------------


def test_grid_disturbance_scenario_loads_with_every_grid_event():
    scenario = load_all()["grid-disturbance"]
    assert {e.kind for e in scenario.events} >= set(GRID_EVENT_KINDS)
    assert scenario.debrief.search == "offline_wash"


@pytest.mark.parametrize(
    "event, message",
    [
        ({"kind": "frequency_dip", "at_h": 1, "duration_h": 1, "offset_hz": 0.2}, "below 0"),
        ({"kind": "high_frequency", "at_h": 1, "duration_h": 1, "offset_hz": -0.2}, "above 0"),
        ({"kind": "high_frequency", "at_h": 1, "duration_h": 1, "offset_hz": 3.0}, "at most"),
        ({"kind": "voltage_sag", "at_h": 1, "duration_h": 1, "depth_pu": 0.9}, "depth_pu"),
        ({"kind": "line_trip", "at_h": 1}, "duration_h is required"),
        ({"kind": "line_trip", "at_h": 1, "duration_h": 2, "mw": 30}, "unknown"),
        ({"kind": "line_trip", "at_h": 2.1, "duration_h": 0.25}, "between two steps"),
    ],
)
def test_bad_grid_events_are_refused(event, message):
    with pytest.raises(ScenarioError, match=message):
        parse_scenario({**MINIMAL, "events": [event]})


def test_events_drive_the_grid_and_the_tail_clears_them():
    scenario = parse_scenario(
        {
            **MINIMAL,
            "events": [
                {"kind": "high_frequency", "at_h": 0, "duration_h": 1, "offset_hz": 0.3},
                {"kind": "voltage_sag", "at_h": 0, "duration_h": 1, "depth_pu": 0.1},
                {"kind": "line_trip", "at_h": 2, "duration_h": 1},
            ],
        }
    )
    scenario = replace(scenario, debrief=replace(scenario.debrief, tail_days=1))
    run = ScenarioRun(scenario)
    run.step()
    assert run.sim.grid.frequency_offset_hz == 0.3
    assert run.sim.grid.voltage_depth_pu == 0.1
    while not run.done:
        run.step()
    trips = [e for e in run.timeline if e.get("event") == "grid_trip"]
    assert [e["what"] for e in trips] == ["trip", "restart"]
    assert trips[0]["at_h"] == 2.0
    assert run.ledger.offline_h == pytest.approx(1.0 + RESTART_H)
    run.run_tail()
    grid = run.sim.grid
    assert (grid.frequency_offset_hz, grid.voltage_depth_pu, grid.line_open) == (0.0, 0.0, False)


def test_a_wash_during_a_line_trip_is_not_logged_as_back_on_the_grid():
    scenario = parse_scenario({**MINIMAL, "duration_h": 14, "events": [{"kind": "line_trip", "at_h": 1, "duration_h": 4}]})
    run = ScenarioRun(scenario)
    while not run.done:
        if run.elapsed_h == 2.0:
            assert run.sim.handle_command({"command": "offline_wash"}).accepted
        run.step()
    trips = [(e["at_h"], e["what"]) for e in run.timeline if e.get("event") == "grid_trip"]
    assert trips == [(1.0, "trip"), (10.0, "restart")]
