import json
import math
import os
import time as wallclock
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from turbineiq.plant.bus import decode_command
from turbineiq.twin.advisor import (
    FILTER,
    WASH,
    AdvisorConfig,
    Economics,
    MaintenanceAdvisor,
    Recommendation,
    Sensitivity,
)
from turbineiq.twin.estimator import BASELINING, UPDATED, HealthEstimate
from turbineiq.twin.recommendations import command_for, decide, recommendation_id

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")

MQTT_PORT = int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883))
START = datetime(2026, 1, 1, tzinfo=timezone.utc)
# USD/h per unit health delta (flow, eta_c, eta_t) and per mbar; round numbers.
GRADIENT = np.array([1000.0, 2000.0, 4000.0])


class StubLossModel:
    def __init__(self, margin_per_h=800.0, per_mbar=2.0):
        self.economics = Economics()
        self._sens = Sensitivity(margin_per_h, GRADIENT, per_mbar)
        self.loads = []

    def sensitivity(self, ambient_c, ambient_bar, load_mw=None):
        self.loads.append(load_mw)
        if load_mw is not None:
            # Part load: the output is held, so fouling costs only fuel.
            return Sensitivity(300.0, GRADIENT / 4, self._sens.d_margin_d_filter / 4, load_mw)
        return self._sens

    def downtime_cost(self, hours, ambient_c, ambient_bar, load_mw=None):
        return self.sensitivity(ambient_c, ambient_bar, load_mw).margin_per_h * hours


def _estimate(hour, flow=0.0, eta_c=0.0, eta_t=0.0, status=UPDATED):
    return HealthEstimate(
        time=START + timedelta(hours=hour),
        status=status,
        mean={
            "compressor_flow_delta": flow,
            "compressor_efficiency_delta": eta_c,
            "turbine_efficiency_delta": eta_t,
        },
        std=dict.fromkeys(("a", "b", "c"), 0.001),
    )


def _tags(dp=5.0, igv=0.0, mw=42.0):
    return {"AMB_T": 25.0, "AMB_P": 0.995, "FILTER_DP": dp, "IGV": igv, "DWATT": mw}


def test_economics_margin() -> None:
    e = Economics()
    assert e.fuel_price_per_kg == pytest.approx(0.1425)
    assert e.margin_per_h(45.0, 2.5) == pytest.approx(45 * 50 - 2.5 * 3600 * 0.1425)
    assert e.placeholder


def test_wash_recommended_when_loss_area_reaches_cost() -> None:
    advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=1))
    # Fouling grows linearly: -1 % flow and -1 % eta_c per 500 h.
    slope = 0.01 / 500
    loss_per_h2 = slope * (1000 + 2000) * advisor.effectiveness  # USD/h per hour
    cost = 15_000 + 800 * 8
    expected_h = math.sqrt(2 * cost / loss_per_h2)

    recommended_at = None
    for hour in range(0, 3000, 4):
        recs = advisor.update(_estimate(hour, -slope * hour, -slope * hour), _tags())
        if recs:
            assert recommended_at is None, "must not repeat while pending"
            (rec,) = recs
            assert rec.kind == WASH and rec.command == {"command": WASH}
            assert "placeholders" in rec.justification
            assert rec.figures["wash_cost_usd"] == pytest.approx(cost)
            recommended_at = hour
    assert recommended_at == pytest.approx(expected_h, rel=0.05)


def _dusty_year(factor: float) -> list[tuple[int, str]]:
    """Two steady cycles, then fouling that jumps up and levels off. (hour, reason) per wash."""

    config = AdvisorConfig(loss_smoothing_h=1, wash_effectiveness=1.0, wash_overdue_factor=factor)
    advisor = MaintenanceAdvisor(StubLossModel(), config)
    washes, last = [], 0
    for hour in range(0, 6000, 4):
        age = hour - last
        # Steady: the loss triangle reaches the cost after about 1,000 h, at about 43 USD/h.
        # Dusty: up to 70 USD/h within 100 h, then flat, so the score stays far below the cost.
        loss = 70.0 * min(age / 100, 1.0) if len(washes) >= 2 else 0.043 * age
        for rec in advisor.update(_estimate(hour, 0.0, -loss / 2000), _tags()):
            washes.append((age, rec.justification))
            advisor.on_maintenance(rec.kind, START + timedelta(hours=hour))
            last = hour
    return washes


def test_a_levelled_off_loss_is_washed_after_a_usual_cycle() -> None:
    stuck, fixed = _dusty_year(0.0), _dusty_year(1.0)
    assert len(stuck) == 2  # the cost rule alone never washes again
    assert len(fixed) >= 4
    usual = [age for age, _ in fixed[:2]]
    assert [age for age, _ in stuck] == usual  # the steady cycles are not touched
    for age, reason in fixed[2:]:
        assert age == pytest.approx(sum(usual) / 2, abs=8)
        assert "levelled off" in reason and "lowers the long-run average" not in reason


def test_a_long_cycle_with_little_loss_is_not_overdue() -> None:
    """Clean air: the unit outlasts its usual cycle, but loses too little to wash."""

    advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=1))
    advisor._wash_cycles.append((1000.0, 43.0))
    for hour in range(0, 2000, 4):
        assert advisor.update(_estimate(hour, 0.0, -0.005), _tags()) == []


def _steady_unit(residual: float, tau_h: float, wash_every_h: int | None = None, **config) -> float:
    """Average cost (USD/h) of fouling and washes on a unit that fouls towards 70 USD/h.

    Counted over whole cycles, from the eighth wash on, once the cycles repeat.
    """

    advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=4, **config))
    level, last, total, washes = 0.0, 0, 0.0, []
    for hour in range(0, 30_000, 4):
        level = 1.0 - (1.0 - level) * math.exp(-4 / tau_h)
        total += 70.0 * level * 4
        if wash_every_h is None:
            recs = advisor.update(_estimate(hour, -0.035 * level, -0.0175 * level), _tags())
            wash = any(rec.kind == WASH for rec in recs)
        else:
            wash = hour - last >= wash_every_h
        if wash:
            advisor.on_maintenance(WASH, START + timedelta(hours=hour))
            level, last, total = level * residual, hour, total + 15_000 + 800 * 8
            washes.append((hour, total))
    (h0, t0), (h1, t1) = washes[7], washes[-1]
    return (t1 - t0) / (h1 - h0)


@pytest.mark.parametrize(("residual", "tau_h"), [(0.1, 1200.0), (0.25, 1200.0), (0.25, 700.0)])
def test_the_whole_cycle_rule_finds_the_best_steady_interval(residual, tau_h) -> None:
    best = min(_steady_unit(residual, tau_h, wash_every_h=d * 24) for d in range(15, 130, 3))
    whole = _steady_unit(residual, tau_h, wash_whole_cycle=True)
    plain = _steady_unit(residual, tau_h)
    assert whole <= best * 1.002
    assert whole < plain


def _run_loads(part_load, hours: int = 3000, **config):
    """Washes and decision figures of a fouling unit; ``part_load(hour)`` says when it runs at 30 MW."""

    advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(**config))
    level, washes, figures, cycling = 0.0, [], [], []
    for hour in range(0, hours, 4):
        level = 1.0 - (1.0 - level) * math.exp(-4 / 1200)
        tags = _tags(igv=12.0, mw=30.0) if part_load(hour) else _tags()
        recs = advisor.update(_estimate(hour, -0.035 * level, -0.0175 * level), tags)
        figures.append(advisor.last_figures)
        cycling.append(advisor.cycling)
        if any(rec.kind == WASH for rec in recs):
            washes.append(hour)
            advisor.on_maintenance(WASH, START + timedelta(hours=hour))
            level *= 0.2
    return washes, figures, cycling


def test_a_cycling_unit_keeps_the_plain_wash_rule() -> None:
    def night(hour: int) -> bool:
        return hour % 24 in (0, 4, 20)

    plain = _run_loads(night, hours=8000)
    split = _run_loads(night, hours=8000, wash_whole_cycle=True)
    assert len(plain[0]) >= 2 and all(split[2])
    assert split[:2] == plain[:2]  # same washes, same figures at every step
    # At steady load the two rules differ.
    assert _run_loads(lambda hour: False, wash_whole_cycle=True)[0] != _run_loads(lambda hour: False)[0]


def test_cycling_is_judged_from_the_load_of_the_last_week() -> None:
    odd = _run_loads(lambda hour: hour == 400, hours=1000)[2]
    assert not any(odd)  # one reading is not cycling
    weekly = _run_loads(lambda hour: hour % 168 in (0, 4), hours=1000)[2]
    assert all(weekly[42:])  # one night shift a week is
    stopped = _run_loads(lambda hour: hour < 500 and hour % 24 < 12, hours=1000)[2]
    assert stopped[500 // 4] and not stopped[-1]  # and it ends a week after the last ones


def test_a_unit_that_stops_cycling_changes_rule_without_a_jump() -> None:
    _, figures, cycling = _run_loads(lambda hour: hour < 500 and hour % 24 < 12, hours=800, wash_whole_cycle=True)
    change = next(i for i in range(130, len(cycling)) if not cycling[i])
    before, after = figures[change - 1], figures[change]
    assert after["wash_loss_since_last_usd"] == pytest.approx(before["wash_loss_since_last_usd"] / 0.9, rel=0.05)


def test_baselining_estimates_are_ignored() -> None:
    advisor = MaintenanceAdvisor(StubLossModel())
    assert advisor.update(_estimate(0, -0.5, -0.5, status=BASELINING), _tags()) == []


def test_wash_resets_tracking_and_learns_effectiveness() -> None:
    advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=1))
    for hour in range(0, 100, 4):
        advisor.update(_estimate(hour, -0.02, -0.02), _tags())
    advisor.on_maintenance(WASH, START + timedelta(hours=100))
    # The wash recovers 60 % of the fouling since the reference.
    for hour in range(108, 140, 4):
        advisor.update(_estimate(hour, -0.008, -0.008), _tags())
    assert advisor.outcomes and advisor.outcomes[0].effectiveness == pytest.approx(0.6)
    rate = AdvisorConfig().effectiveness_learning_rate
    assert advisor.effectiveness == pytest.approx((1 - rate) * 0.9 + rate * 0.6)
    # What the wash did not recover becomes the new reference: no loss now.
    advisor.update(_estimate(144, -0.008, -0.008), _tags())
    assert advisor.last_figures["wash_loss_rate_usd_h"] == 0


def test_filter_change_recommended_from_measured_pressure_drop() -> None:
    advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=1))
    kinds = []
    for hour in range(0, 6000, 8):
        dp = 5.0 + 0.006 * hour
        kinds += [r.kind for r in advisor.update(_estimate(hour), _tags(dp))]
    assert kinds == [FILTER]


def test_part_load_prices_losses_at_the_held_output() -> None:
    model = StubLossModel()
    base = MaintenanceAdvisor(model, AdvisorConfig(loss_smoothing_h=1))
    part = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=1))
    for hour in range(0, 200, 4):
        base.update(_estimate(hour, -0.01, -0.01), _tags())
        part.update(_estimate(hour, -0.01, -0.01), _tags(igv=12.0, mw=30.4))
    assert model.loads[-1] is None
    assert part.loss_model.loads[-1] == pytest.approx(30.4)
    assert part.last_figures["operating_point"] == "part load 30 MW"
    # Same fouling, a quarter of the cost per hour at this (stub) part load.
    assert part.last_figures["wash_loss_rate_usd_h"] == pytest.approx(
        base.last_figures["wash_loss_rate_usd_h"] / 4
    )
    # Downtime at part load forgoes less margin.
    assert part.last_figures["wash_cost_usd"] < base.last_figures["wash_cost_usd"]


def test_filter_change_recommended_at_the_pressure_limit_whatever_the_cost() -> None:
    # A filter so cheap to run dirty that the cost rule would wait for ever.
    advisor = MaintenanceAdvisor(StubLossModel(per_mbar=0.0), AdvisorConfig(loss_smoothing_h=1))
    assert advisor.update(_estimate(0), _tags(29.9)) == []
    (rec,) = advisor.update(_estimate(4), _tags(30.0))
    assert rec.kind == FILTER and "30 mbar limit" in rec.justification
    assert advisor.update(_estimate(8), _tags(31.0)) == []  # not repeated while pending


def test_rejected_recommendation_can_be_raised_again() -> None:
    advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=1))
    raised = []
    for hour in range(0, 4000, 4):
        recs = advisor.update(_estimate(hour, -hour * 4e-5, -hour * 4e-5), _tags())
        if recs:
            raised.append(hour)
            advisor.on_decision(WASH, approved=False)
    assert len(raised) > 1


class _Cursor:
    def __init__(self, row):
        self.row, self.sql = row, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.sql.append((sql, params))

    def fetchone(self):
        return self.row


class _Connection:
    def __init__(self, row):
        self.cursor_obj = _Cursor(row)
        self.committed = self.rolled_back = False

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


def test_decision_needs_a_name_and_an_open_recommendation() -> None:
    payload = {"command": {"command": WASH}, "figures": {}}
    connection = _Connection(("TIQ-SIM-6B03-001", WASH, json.dumps(payload)))
    with pytest.raises(ValueError):
        decide(connection, 7, True, "  ")
    decision = decide(connection, 7, True, "Anis")
    assert connection.committed
    sql, params = connection.cursor_obj.sql[-1]
    assert "status = 'open'" in sql and params[0] == "approved" and params[1] == "Anis"

    command = decode_command(command_for(decision))
    assert command == {"command": WASH, "request_id": "rec-7"}
    assert recommendation_id(command["request_id"]) == 7
    assert recommendation_id("manual") is None

    closed = _Connection(None)
    with pytest.raises(ValueError):
        decide(closed, 8, False, "Anis")
    assert closed.rolled_back


@pytest.mark.skipif(
    os.environ.get("TURBINEIQ_INTEGRATION") != "1",
    reason="set TURBINEIQ_INTEGRATION=1 with the compose stack running",
)
def test_approved_recommendation_reaches_simulator_and_is_logged(tmp_path) -> None:
    import paho.mqtt.client as mqtt
    import psycopg

    from turbineiq.plant.bus import command_topic
    from turbineiq.plant.run import connect, run
    from turbineiq.plant.simulator import PlantSimulator
    from turbineiq.twin.ingest import Ingestor, attach, database_dsn
    from turbineiq.twin.recommendations import insert

    asset = "TIQ-SIM-6B03-001"
    start = datetime(2034, 1, 1, tzinfo=timezone.utc)
    with psycopg.connect(database_dsn()) as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM command_log WHERE sent_at >= %s", (start,))
            cursor.execute("DELETE FROM recommendation WHERE created_at >= %s", (start,))
        connection.commit()
        rec = Recommendation(start, WASH, {"command": WASH}, "test wash", {})
        rec_id = insert(connection, asset, rec)
        decision = decide(connection, rec_id, True, "integration-test")

        ingestor = Ingestor(connection, asset)
        listener = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="tiq-test-ingest5")
        listener.on_connect = lambda c, *_: attach(c, ingestor)
        listener.connect("127.0.0.1", MQTT_PORT)
        listener.loop_start()
        wallclock.sleep(0.5)

        sim = PlantSimulator(start=start)
        plant = connect("127.0.0.1", MQTT_PORT, "tiq-test-plant5")
        run(sim, plant, steps=1, speed=0, truth_path=None)  # subscribes to commands
        approver = connect("127.0.0.1", MQTT_PORT, "tiq-test-approver5")
        approver.publish(command_topic(asset), command_for(decision), qos=1).wait_for_publish(5)
        approver.disconnect()
        wallclock.sleep(0.3)
        run(sim, plant, steps=2, speed=0, truth_path=None)
        plant.disconnect()
        wallclock.sleep(1.0)
        listener.loop_stop()
        listener.disconnect()

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT recommendation_id, command->>'command', target FROM command_log "
                "WHERE sent_at >= %s",
                (start,),
            )
            rows = cursor.fetchall()
            cursor.execute("SELECT status, decided_by FROM recommendation WHERE id = %s", (rec_id,))
            status = cursor.fetchone()
    assert sim.status == WASH
    assert rows == [(rec_id, WASH, "simulator")]
    assert status == ("approved", "integration-test")


def test_cycling_unit_holds_a_due_wash_for_the_next_part_load_period() -> None:
    def run(cycling: bool, window: float):
        advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=1, wash_low_load_window_h=window))
        slope = 0.01 / 500
        for hour in range(0, 3000, 4):
            night = cycling and hour % 24 < 12
            tags = _tags(igv=12.0, mw=30.0) if night else _tags()
            recs = advisor.update(_estimate(hour, -slope * hour, -slope * hour), tags)
            if recs:
                return hour, night, recs[0], advisor
        return None

    hour, night, rec, _ = run(cycling=True, window=24.0)
    assert night, "a cycling unit is washed in its part-load period"
    assert "held for this part-load period" in rec.justification
    # Without the window, or on a base-load unit, the wash is not held.
    free_hour, _, free_rec, _ = run(cycling=True, window=0.0)
    assert free_hour <= hour
    assert "held" not in free_rec.justification
    base_hour, base_night, base_rec, _ = run(cycling=False, window=24.0)
    assert not base_night and "held" not in base_rec.justification


def test_a_unit_that_stopped_cycling_is_not_held() -> None:
    slope = 0.01 / 500

    def first(part_load_first: bool):
        advisor = MaintenanceAdvisor(StubLossModel(), AdvisorConfig(loss_smoothing_h=1))
        if part_load_first:
            advisor.update(_estimate(0, 0.0, 0.0), _tags(igv=12.0, mw=30.0))
        for hour in range(4, 4000, 4):
            recs = advisor.update(_estimate(hour, -slope * hour, -slope * hour), _tags())
            if recs:
                return hour, recs[0]

    hour, rec = first(part_load_first=True)
    assert "held" not in rec.justification
    # Same timing as a base-load unit, give or take the extra first sample.
    assert abs(hour - first(part_load_first=False)[0]) <= 4
