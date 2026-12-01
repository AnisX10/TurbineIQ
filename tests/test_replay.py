import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from turbineiq.plant.degradation import DegradationState
from turbineiq.plant.sensors import SensorModel
from turbineiq.plant.simulator import PlantSimulator
from turbineiq.twin.advisor import WASH, Recommendation
from turbineiq.twin.estimator import HEALTH_PARAMETERS, UPDATED, HealthEstimate, HealthEstimator
from turbineiq.twin.replay import Mapping, main, messages, replay

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")

PSI_TO_BAR = 0.0689476
LB_TO_KG = 0.45359237
INH2O_TO_MBAR = 2.4908891

# A made-up historian layout in US field units, gauge pressures and local time.
FIELD_MAPPING = {
    "asset_id": "SITE-GT1",
    "time_column": "Timestamp",
    "timezone": "Europe/Paris",
    "tags": {
        "AMB_T": {"column": "AMB_F", "scale": 5 / 9, "offset": -32 * 5 / 9},
        "AMB_P": {"column": "BARO_PSIA", "scale": PSI_TO_BAR},
        "FILTER_DP": {"column": "FILT_INH2O", "scale": INH2O_TO_MBAR},
        "CTIM": {"column": "CTIM_F", "scale": 5 / 9, "offset": -32 * 5 / 9},
        "CTD": {"column": "CTD_F", "scale": 5 / 9, "offset": -32 * 5 / 9},
        "CPD": {"column": "CPD_PSIG", "scale": PSI_TO_BAR, "plus": "AMB_P"},
        "IGV": {"column": "IGV_DEG"},
        "FUEL_FLOW": {"column": "FQG_LBS", "scale": LB_TO_KG},
        "TTXM": {"column": "TTXM_F", "scale": 5 / 9, "offset": -32 * 5 / 9},
        "DWATT": {"column": "MW"},
    },
    "running_if": {"tag": "DWATT", "above": 5.0},
}


def _to_field(tags: dict) -> dict:
    f = lambda c: c * 9 / 5 + 32  # noqa: E731
    return {
        "AMB_F": f(tags["AMB_T"]),
        "BARO_PSIA": tags["AMB_P"] / PSI_TO_BAR,
        "FILT_INH2O": tags["FILTER_DP"] / INH2O_TO_MBAR,
        "CTIM_F": f(tags["CTIM"]),
        "CTD_F": f(tags["CTD"]),
        "CPD_PSIG": (tags["CPD"] - tags["AMB_P"]) / PSI_TO_BAR,
        "IGV_DEG": tags["IGV"],
        "FQG_LBS": tags["FUEL_FLOW"] / LB_TO_KG,
        "TTXM_F": f(tags["TTXM"]),
        "MW": tags["DWATT"],
    }


def _field_row(stamp: str, **overrides) -> dict:
    tags = {
        "AMB_T": 15.0,
        "AMB_P": 1.0,
        "FILTER_DP": 6.0,
        "CTIM": 15.5,
        "CTD": 340.0,
        "CPD": 11.8,
        "IGV": 0.0,
        "FUEL_FLOW": 2.6,
        "TTXM": 545.0,
        "DWATT": 42.0,
    }
    tags.update(overrides)
    return {"Timestamp": stamp, **_to_field(tags)}


def test_mapping_converts_field_units_and_gauge_pressure() -> None:
    frame = pd.DataFrame(
        [
            _field_row("2026-07-01 10:00"),
            _field_row("2026-07-01 09:00", AMB_P=0.97, DWATT=0.0),
        ]
    )
    out = list(messages(frame, Mapping.from_dict(FIELD_MAPPING)))

    # Rows come out in time order; naive stamps are read in the site time zone.
    assert [m["time"] for m in out] == ["2026-07-01T09:00:00+02:00", "2026-07-01T10:00:00+02:00"]
    assert [m["seq"] for m in out] == [1, 2]
    assert [m["status"] for m in out] == ["stopped", "running"]
    first, second = out[0]["tags"], out[1]["tags"]
    assert second["CTD"] == pytest.approx(340.0)
    assert second["FUEL_FLOW"] == pytest.approx(2.6)
    assert second["FILTER_DP"] == pytest.approx(6.0)
    # Gauge CPD is made absolute with that row's own ambient pressure.
    assert second["CPD"] == pytest.approx(11.8)
    assert first["CPD"] == pytest.approx(11.8)
    assert first["AMB_P"] == pytest.approx(0.97)


def test_blank_cells_are_left_out_not_zeroed() -> None:
    row = _field_row("2026-07-01 10:00")
    row["CTD_F"] = ""
    out = next(messages(pd.DataFrame([row]), Mapping.from_dict(FIELD_MAPPING)))
    assert "CTD" not in out["tags"]
    assert out["tags"]["DWATT"] == pytest.approx(42.0)


def test_mapping_errors_are_explicit() -> None:
    with pytest.raises(ValueError, match="not a TurbineIQ tag"):
        Mapping.from_dict({**FIELD_MAPPING, "tags": {"GT1_MW": {"column": "x"}}})
    bad_plus = json.loads(json.dumps(FIELD_MAPPING))
    bad_plus["tags"]["CPD"]["plus"] = "NOT_MAPPED"
    with pytest.raises(ValueError, match="plus"):
        Mapping.from_dict(bad_plus)

    # The public UCI CCPP data set has AT, AP, RH, V and PE only.
    uci = Mapping.from_dict(
        {
            "asset_id": "UCI",
            "time_column": "t",
            "tags": {
                "AMB_T": {"column": "AT"},
                "AMB_P": {"column": "AP", "scale": 0.001},
                "DWATT": {"column": "PE"},
            },
        }
    )
    with pytest.raises(ValueError, match="CTD"):
        next(messages(pd.DataFrame({"t": [], "AT": [], "AP": [], "PE": []}), uci))

    frame = pd.DataFrame([_field_row("2026-07-01 10:00")]).drop(columns="TTXM_F")
    with pytest.raises(ValueError, match="TTXM_F"):
        next(messages(frame, Mapping.from_dict(FIELD_MAPPING)))


@pytest.fixture(scope="module")
def offdesign():
    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    return Ge6b03OffDesign()


def test_replay_of_a_field_unit_export_recovers_hidden_degradation(offdesign, tmp_path) -> None:
    degraded = DegradationState(
        fouling_flow=-0.025,
        fouling_efficiency=-0.018,
        compressor_wear=-0.004,
        turbine_wear=-0.008,
        filter_dp_mbar=10.0,
    )
    sim = PlantSimulator(
        offdesign=offdesign,
        start=datetime(2026, 4, 1, tzinfo=timezone.utc),
        step_minutes=60,
        seed=3,
        degradation=degraded,
        sensors=SensorModel(seed=3),
    )
    rows, live = [], []
    for hour in range(16):
        if hour == 6:
            sim.handle_command({"command": "load_setpoint", "mw": 32})
        telemetry, _ = sim.step()
        message = telemetry.to_message()
        live.append(message)
        stamp = datetime.fromisoformat(message["time"]).strftime("%Y-%m-%d %H:%M")
        rows.append({"Timestamp": stamp, **_to_field(message["tags"])})
    export = tmp_path / "export.csv"
    pd.DataFrame(rows).to_csv(export, index=False)
    mapping = {**FIELD_MAPPING, "timezone": "UTC"}

    estimator = HealthEstimator(offdesign=offdesign)
    frame = pd.read_csv(export)
    out = list(replay(messages(frame, Mapping.from_dict(mapping)), estimator, baseline_samples=0))

    assert len(out) == 16 and out[-1]["status"] == UPDATED
    estimate = np.array([out[-1][name] for name in HEALTH_PARAMETERS])
    health = sim.degradation.health()
    truth = np.array([getattr(health, name) for name in HEALTH_PARAMETERS])
    error_pts = np.abs(estimate - truth) * 100
    assert np.all(error_pts < [0.3, 0.3, 0.2]), error_pts
    assert not any(row["sensor_alarm"] for row in out)

    # Gate 6: the same twin gives the same answer on the recorded file as on
    # the live stream (differences come only from unit round trips).
    online = HealthEstimator(offdesign=offdesign)
    for message in live:
        reference = online.update(message)
    for name in HEALTH_PARAMETERS:
        assert out[-1][name] == pytest.approx(reference.mean[name], abs=2e-4)


class _FakeEstimator:
    baseline = None

    def __init__(self) -> None:
        self.baseline_requested = None

    def begin_baseline(self, samples: int) -> None:
        self.baseline_requested = samples

    def update(self, message: dict) -> HealthEstimate:
        return HealthEstimate(
            time=datetime.fromisoformat(message["time"]),
            status=UPDATED,
            mean=dict.fromkeys(HEALTH_PARAMETERS, -0.01),
            std=dict.fromkeys(HEALTH_PARAMETERS, 0.002),
        )


class _FakeAdvisor:
    def __init__(self) -> None:
        self.decisions: list[tuple[str, bool]] = []

    def update(self, estimate, tags):
        if estimate.time.hour == 2:
            return [Recommendation(estimate.time, WASH, {"command": WASH}, "wash now", {})]
        return []

    def on_decision(self, kind: str, approved: bool) -> None:
        self.decisions.append((kind, approved))


def _stream(hours: int):
    start = datetime(2026, 7, 1, tzinfo=timezone.utc)
    for hour in range(hours):
        yield {
            "time": (start + timedelta(hours=hour)).isoformat(),
            "asset_id": "SITE-GT1",
            "seq": hour + 1,
            "status": "running",
            "tags": {"AMB_T": 20.0},
        }


def test_replay_marks_recommendations_advisory_and_never_holds_them() -> None:
    estimator, advisor = _FakeEstimator(), _FakeAdvisor()
    rows = list(replay(_stream(4), estimator, advisor, baseline_samples=12))

    assert estimator.baseline_requested == 12
    notes = [row["advisory_recommendation"] for row in rows]
    assert notes[:2] == [None, None] and notes[3] is None
    (note,) = json.loads(notes[2])
    assert note == {"kind": WASH, "advisory": True, "justification": "wash now"}
    # Nothing waits for an approval that cannot come.
    assert advisor.decisions == [(WASH, False)]


def test_replay_module_has_no_command_path() -> None:
    import inspect

    import turbineiq.twin.replay as module

    source = inspect.getsource(module)
    for forbidden in ("command_topic", "paho", "psycopg", "publish("):
        assert forbidden not in source


def test_cli_rejects_an_incomplete_mapping(tmp_path) -> None:
    mapping = tmp_path / "mapping.json"
    mapping.write_text(
        json.dumps({"asset_id": "X", "time_column": "t", "tags": {"DWATT": {"column": "MW"}}})
    )
    export = tmp_path / "export.csv"
    export.write_text("t,MW\n2026-01-01 00:00,40\n")
    with pytest.raises(ValueError, match="mapping lacks tags"):
        main([str(export), "--mapping", str(mapping), "--out", str(tmp_path / "o.csv")])
