import json
import os
import threading
import time
from datetime import datetime, timezone

import pytest

from turbineiq.plant.bus import (
    ContractError,
    decode_command,
    decode_telemetry,
    encode_command,
    encode_telemetry,
)
from turbineiq.plant.degradation import (
    DegradationRates,
    DegradationState,
    advance,
    filter_change,
    offline_wash,
)
from turbineiq.plant.sensors import AUX_TAGS, GRID_TAGS, TAGS, SensorModel
from turbineiq.plant.simulator import (
    AMBIENT_TAGS,
    FILTER_TRIP,
    OFFLINE_WASH,
    RUNNING,
    AmbientProfile,
    PlantSimulator,
)
from turbineiq.twin.ingest import Ingestor, telemetry_rows

MQTT_PORT = int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883))

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")


@pytest.fixture(scope="module")
def offdesign():
    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    return Ge6b03OffDesign()


@pytest.fixture
def simulator(offdesign):
    return PlantSimulator(offdesign=offdesign, start=datetime(2026, 7, 1, tzinfo=timezone.utc))


# -- degradation -------------------------------------------------------------


def test_fouling_approaches_asymptote_and_wash_recovers_most_of_it() -> None:
    rates = DegradationRates()
    state = advance(DegradationState(), 5 * rates.fouling_time_constant_h, rates)
    assert state.fouling_flow == pytest.approx(rates.fouling_flow_asymptote, rel=0.01)
    assert state.compressor_wear < 0 and state.turbine_wear < 0
    assert state.filter_dp_mbar > rates.filter_dp_trip_mbar  # no cap: the simulator trips

    washed = offline_wash(state, rates)
    assert washed.fouling_flow == pytest.approx(state.fouling_flow * rates.wash_residual_fraction)
    assert washed.compressor_wear == state.compressor_wear  # wear is not recoverable
    assert filter_change(washed, rates).filter_dp_mbar == rates.filter_clean_dp_mbar


def test_filter_pressure_drop_accelerates_and_does_not_depend_on_step_size() -> None:
    rates = DegradationRates()
    dp = [rates.filter_dp(h) for h in (0, 1000, 2000, 3000)]
    rises = [b - a for a, b in zip(dp, dp[1:], strict=False)]
    assert rises[0] < rises[1] < rises[2]  # dust cake: each 1000 h costs more
    assert rates.filter_dp(2500) == pytest.approx(20.0, abs=0.5)  # the common alarm
    one = advance(DegradationState(), 1800, rates)
    many = DegradationState()
    for _ in range(450):
        many = advance(many, 4, rates)
    assert many.filter_dp_mbar == pytest.approx(one.filter_dp_mbar, rel=1e-9)
    # A dust season loads the filter faster, by the same dust-held measure.
    dusty = advance(DegradationState(), 600, rates, environment_multiplier=3.0)
    assert dusty.filter_dp_mbar == pytest.approx(one.filter_dp_mbar, rel=1e-9)


def test_degradation_is_monotonic_and_rejects_negative_time() -> None:
    a = advance(DegradationState(), 100)
    b = advance(a, 100)
    assert b.fouling_flow < a.fouling_flow < 0
    assert b.fired_hours == 200
    with pytest.raises(ValueError):
        advance(a, -1)


# -- sensors -----------------------------------------------------------------


def test_sensor_model_is_deterministic_and_drifts() -> None:
    truth = {tag: 100.0 for tag in TAGS}
    assert SensorModel(seed=3).measure(truth) == SensorModel(seed=3).measure(truth)
    drifting = SensorModel(seed=3, drift_per_hour={"TTXM": 0.1})
    drifting.tick(100)
    clean = SensorModel(seed=3)
    assert drifting.measure(truth)["TTXM"] - clean.measure(truth)["TTXM"] == pytest.approx(10.0)
    with pytest.raises(ValueError):
        SensorModel(drift_per_hour={"FIRING_T": 1.0})
    with pytest.raises(ValueError):
        clean.measure_subset({"FIRING_T": 1100.0})


def test_ambient_profile_is_hot_in_summer_afternoons() -> None:
    profile = AmbientProfile()
    july_afternoon = profile.temperature_c(datetime(2026, 7, 19, 15, tzinfo=timezone.utc))
    january_dawn = profile.temperature_c(datetime(2026, 1, 15, 3, tzinfo=timezone.utc))
    assert july_afternoon > 38
    assert january_dawn < 6


# -- bus contract ------------------------------------------------------------


def _message(**overrides):
    message = {
        "time": "2026-07-01T00:15:00+00:00",
        "asset_id": "TIQ-SIM-6B03-001",
        "seq": 1,
        "status": "running",
        "tags": {"AMB_T": 30.0, "DWATT": 40.0},
    }
    message.update(overrides)
    return message


def test_telemetry_contract_round_trips() -> None:
    assert decode_telemetry(encode_telemetry(_message())) == _message()


@pytest.mark.parametrize(
    "bad",
    [
        _message(degradation={"fouling_flow": -0.02}),  # extra top-level field
        _message(tags={"AMB_T": 30.0, "FIRING_T": 1110.0}),  # hidden quantity as a tag
        _message(tags={"AMB_T": float("nan")}),
        _message(time="2026-07-01T00:15:00"),  # no timezone
        _message(seq=True),
    ],
)
def test_telemetry_contract_rejects_leaks_and_bad_values(bad) -> None:
    with pytest.raises(ContractError):
        encode_telemetry(bad)


def test_command_contract() -> None:
    assert decode_command(encode_command("load_setpoint", mw=30)) == {
        "command": "load_setpoint",
        "mw": 30,
    }
    for payload in (
        b"not json",
        b"[]",
        b'{"command": "trip_unit"}',
        b'{"command": "base_load", "x": 1}',
    ):
        with pytest.raises(ContractError):
            decode_command(payload)


# -- simulator ---------------------------------------------------------------


def test_simulator_publishes_only_contract_tags(simulator) -> None:
    telemetry, truth = simulator.step()
    assert telemetry.status == RUNNING
    assert set(telemetry.tags) == set(TAGS)
    decode_telemetry(encode_telemetry(telemetry.to_message()))
    # Hidden state lives only in the truth record.
    assert "degradation" not in telemetry.to_message()
    assert truth.degradation["fired_hours"] == pytest.approx(0.25)
    assert truth.firing_temperature_c is not None


def test_simulator_follows_load_setpoint_and_refuses_unsafe_commands(simulator) -> None:
    assert simulator.handle_command({"command": "load_setpoint", "mw": 30}).accepted
    _, truth = simulator.step()
    assert truth.true_tags["DWATT"] == pytest.approx(30.0, rel=1e-3)
    assert truth.true_tags["IGV"] > 0

    assert not simulator.handle_command({"command": "load_setpoint", "mw": 5}).accepted
    assert not simulator.handle_command({"command": "load_setpoint", "mw": "30"}).accepted
    assert not simulator.handle_command({"command": "trip_unit"}).accepted
    assert not simulator.handle_command({"command": "base_load", "target": "dcs"}).accepted

    assert simulator.handle_command({"command": "base_load"}).accepted
    _, truth = simulator.step()
    assert truth.mode == "base_load"


def test_offline_wash_stops_firing_and_recovers_output(offdesign) -> None:
    sim = PlantSimulator(
        offdesign=offdesign,
        start=datetime(2026, 7, 1, tzinfo=timezone.utc),
        degradation=DegradationState(fouling_flow=-0.03, fouling_efficiency=-0.02),
        step_minutes=60,
    )
    _, before = sim.step()
    assert sim.handle_command({"command": "offline_wash"}).accepted
    assert not sim.handle_command({"command": "filter_change"}).accepted  # already offline

    offline = [sim.step() for _ in range(8)]
    for telemetry, truth in offline:
        assert telemetry.status == OFFLINE_WASH
        # Offline: ambient tags, plus the synthetic skid, generator and grid readings that still read.
        assert set(telemetry.tags) - AUX_TAGS - GRID_TAGS == set(AMBIENT_TAGS)
        assert telemetry.tags["GEN_BKR"] == 0.0 and telemetry.tags["LINE_BKR"] == 1.0
        assert truth.degradation["fired_hours"] == before.degradation["fired_hours"]

    telemetry, after = sim.step()
    assert telemetry.status == RUNNING
    assert after.degradation["fouling_flow"] > -0.006
    # Compare with the fouled machine at the same ambient.
    sim.offdesign.apply_health(
        DegradationState(fouling_flow=-0.03, fouling_efficiency=-0.02).health()
    )
    fouled = sim.offdesign.base_load(after.true_tags["AMB_T"], 0.995).point.net_output_mw
    assert after.true_tags["DWATT"] > fouled + 0.5


def test_high_filter_pressure_drop_trips_the_unit(offdesign) -> None:
    rates = DegradationRates()
    sim = PlantSimulator(
        offdesign=offdesign,
        start=datetime(2026, 7, 1, tzinfo=timezone.utc),
        degradation=DegradationState(filter_dp_mbar=rates.filter_dp_trip_mbar - 0.01),
        step_minutes=240,
    )
    statuses = []
    for _ in range(4):
        telemetry, truth = sim.step()
        statuses.append(telemetry.status)
        if telemetry.status == FILTER_TRIP:
            assert not sim.handle_command({"command": "offline_wash"}).accepted
    # 4 h change + 8 h unplanned restart = three 4 h samples offline.
    assert statuses == [FILTER_TRIP, FILTER_TRIP, FILTER_TRIP, RUNNING]
    assert truth.degradation["filter_dp_mbar"] < rates.filter_clean_dp_mbar + 0.1


# -- ingest ------------------------------------------------------------------


class _FakeCursor:
    def __init__(self, sink):
        self.sink = sink

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def executemany(self, sql, rows):
        self.sink.extend(("many", sql, row) for row in rows)

    def execute(self, sql, params):
        self.sink.append(("one", sql, params))


class _FakeConnection:
    def __init__(self):
        self.sink = []
        self.commits = 0

    def cursor(self):
        return _FakeCursor(self.sink)

    def commit(self):
        self.commits += 1


def test_ingest_writes_long_rows_and_rejects_leaks() -> None:
    connection = _FakeConnection()
    ingestor = Ingestor(connection)
    ingestor.on_telemetry(encode_telemetry(_message()))
    ingestor.on_telemetry(json.dumps(_message(truth={"x": 1})).encode())
    ingestor.on_telemetry(encode_telemetry(_message(asset_id="OTHER")))
    assert ingestor.ingested == 1 and ingestor.rejected == 2
    assert [row[2] for row in connection.sink] == telemetry_rows(_message())

    ingestor.on_ack(json.dumps({"accepted": False, "command": {"command": "x"}}).encode())
    ingestor.on_ack(
        json.dumps(
            {
                "accepted": True,
                "command": {"command": "base_load"},
                "time": "2026-07-01T00:00:00+00:00",
            }
        ).encode()
    )
    assert connection.sink[-1][0] == "one" and "command_log" in connection.sink[-1][1]


# -- end to end (needs `docker compose up -d`) --------------------------------


@pytest.mark.skipif(
    os.environ.get("TURBINEIQ_INTEGRATION") != "1",
    reason="set TURBINEIQ_INTEGRATION=1 with the compose stack running",
)
def test_end_to_end_simulator_to_timescaledb(offdesign, tmp_path) -> None:
    import paho.mqtt.client as mqtt
    import psycopg

    from turbineiq.plant.bus import command_topic
    from turbineiq.plant.run import connect, run
    from turbineiq.twin.ingest import attach, database_dsn

    asset = "TIQ-SIM-6B03-001"
    with psycopg.connect(database_dsn()) as connection:
        start = datetime(2031, 1, 1, tzinfo=timezone.utc)  # isolated time window
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM telemetry WHERE time >= %s", (start,))
            cursor.execute("DELETE FROM command_log WHERE sent_at >= %s", (start,))
        connection.commit()

        ingestor = Ingestor(connection, asset)
        listener = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="tiq-test-ingest")
        listener.on_connect = lambda c, *_: attach(c, ingestor)
        listener.connect("127.0.0.1", MQTT_PORT)
        listener.loop_start()
        time.sleep(0.5)

        sim = PlantSimulator(offdesign=offdesign, start=start)
        plant = connect("127.0.0.1", MQTT_PORT, "tiq-test-plant")
        truth = tmp_path / "truth.jsonl"
        # Two base-load steps, then the operator asks for 32 MW. By the second step the broker has
        # answered the plant's first message, so the plant is subscribed; the step ends only once
        # the command has reached it. So the third step always runs at the new load.
        step, steps_done, received = sim.step, [], threading.Event()

        def step_then_command():
            result = step()
            steps_done.append(sim.time)
            if len(steps_done) == 2:
                deliver = plant.on_message
                plant.on_message = lambda *args: (deliver(*args), received.set())
                operator = connect("127.0.0.1", MQTT_PORT, "tiq-test-operator")
                operator.loop_start()
                operator.publish(
                    command_topic(asset), encode_command("load_setpoint", mw=32), qos=1
                ).wait_for_publish(5)
                operator.loop_stop()
                operator.disconnect()
                assert received.wait(10)
            return result

        sim.step = step_then_command
        published = run(sim, plant, steps=7, speed=0, truth_path=truth)
        plant.disconnect()

        deadline = time.time() + 10
        while ingestor.ingested < published and time.time() < deadline:
            time.sleep(0.1)
        time.sleep(0.3)  # let the command ack land as well
        listener.loop_stop()
        listener.disconnect()

        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM telemetry WHERE time >= %s", (start,))
            rows = cursor.fetchone()[0]
            cursor.execute(
                "SELECT avg(value) FROM telemetry WHERE time > %s AND tag = 'DWATT'",
                (steps_done[1],),
            )
            mean_mw = cursor.fetchone()[0]
            cursor.execute("SELECT count(*) FROM command_log WHERE sent_at >= %s", (start,))
            commands = cursor.fetchone()[0]

    assert published == 7
    assert rows == 7 * len(TAGS)
    assert mean_mw == pytest.approx(32.0, rel=0.01)
    assert commands == 1
    truth_lines = truth.read_text().splitlines()
    assert len(truth_lines) == 7 and "degradation" in json.loads(truth_lines[0])
