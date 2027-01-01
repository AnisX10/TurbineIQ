import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from turbineiq.plant.bus import ContractError
from turbineiq.plant.degradation import DegradationState
from turbineiq.plant.sensors import SensorModel
from turbineiq.plant.simulator import PlantSimulator
from turbineiq.twin.baseline import fit_baseline, regressor_row
from turbineiq.twin.estimator import (
    HEALTH_PARAMETERS,
    MEASURED_TAGS,
    NO_GAS_PATH_DATA,
    UPDATED,
    EstimatorConfig,
    HealthEstimator,
    tracking_config,
)
from turbineiq.twin.health_service import HealthService

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")

DEGRADED = DegradationState(
    fouling_flow=-0.025,
    fouling_efficiency=-0.018,
    compressor_wear=-0.004,
    turbine_wear=-0.008,
    filter_dp_mbar=10.0,
)


@pytest.fixture(scope="module")
def plant_model():
    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    return Ge6b03OffDesign()


@pytest.fixture(scope="module")
def twin_model():
    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    return Ge6b03OffDesign()


def _plant(plant_model, drift=None, seed=3):
    return PlantSimulator(
        offdesign=plant_model,
        start=datetime(2026, 4, 1, tzinfo=timezone.utc),
        step_minutes=60,
        seed=seed,
        degradation=DEGRADED,
        sensors=SensorModel(seed=seed, drift_per_hour=drift or {}),
    )


def _truth(sim):
    health = sim.degradation.health()
    return np.array([getattr(health, name) for name in HEALTH_PARAMETERS])


def test_estimator_recovers_hidden_degradation_from_telemetry(plant_model, twin_model) -> None:
    sim = _plant(plant_model)
    estimator = HealthEstimator(offdesign=twin_model)
    for hour in range(16):
        if hour == 6:
            sim.handle_command({"command": "load_setpoint", "mw": 32})
        telemetry, _ = sim.step()
        estimate = estimator.update(telemetry.to_message())
    assert estimate.status == UPDATED
    mean = np.array([estimate.mean[name] for name in HEALTH_PARAMETERS])
    error_pts = np.abs(mean - _truth(sim)) * 100
    assert np.all(error_pts < [0.3, 0.3, 0.2]), error_pts
    # Uncertainty shrinks from the 2 % prior.
    assert all(std < 0.005 for std in estimate.std.values())
    assert estimate.alarm is None


def test_the_error_of_a_short_baseline_is_not_taken_for_a_sensor_fault(twin_model) -> None:
    """Steady residuals of 0.9 standard deviations: a sensor fault after a perfect baseline, but
    no surprise in a warm spell after one fitted on eight cold samples."""

    def row(ctim: float) -> dict[str, float]:
        return {"CTIM": ctim, "DWATT": 40.0, "IGV": 0.0}

    times = [datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i) for i in range(8)]
    cold = [row(5.0 + i) for i in range(8)]
    baseline = fit_baseline(MEASURED_TAGS, cold, [np.zeros(4)] * 8, times)

    def statistic(**config) -> float:
        estimator = HealthEstimator(offdesign=twin_model, config=EstimatorConfig(**config))
        estimator.baseline = baseline
        for _ in range(estimator.config.parity_window):
            estimator._window.append((0.9, np.zeros(4), regressor_row(row(30.0))))
        return estimator._window_statistic()

    assert statistic() == pytest.approx(0.9 * 48**0.5)  # 6.2, over the limit of 5
    assert 0 < statistic(parity_counts_baseline_error=True) < 1


def test_parity_test_flags_sensor_drift_but_not_clean_data(plant_model, twin_model) -> None:
    config = EstimatorConfig(parity_window=12)
    # Clean data: no alarm.
    sim = _plant(plant_model, seed=5)
    estimator = HealthEstimator(offdesign=twin_model, config=config)
    statistics = []
    for _ in range(20):
        telemetry, _ = sim.step()
        estimate = estimator.update(telemetry.to_message())
        if estimate.parity_statistic is not None:
            statistics.append(estimate.parity_statistic)
    assert statistics and estimate.alarm is None
    assert max(map(abs, statistics)) < config.parity_threshold

    # Exhaust thermocouple average drifting 1 K/h.
    sim = _plant(plant_model, drift={"TTXM": 1.0}, seed=6)
    estimator = HealthEstimator(offdesign=twin_model, config=config)
    for _ in range(24):
        telemetry, _ = sim.step()
        estimate = estimator.update(telemetry.to_message())
        if estimate.alarm is not None:
            break
    assert estimate.alarm is not None
    assert abs(estimate.alarm.statistic) > config.parity_threshold


def test_offline_samples_only_widen_uncertainty(plant_model, twin_model) -> None:
    sim = _plant(plant_model)
    estimator = HealthEstimator(offdesign=twin_model)
    telemetry, _ = sim.step()
    first = estimator.update(telemetry.to_message())
    assert sim.handle_command({"command": "offline_wash"}).accepted
    estimator.on_maintenance("offline_wash")
    telemetry, _ = sim.step()
    offline = estimator.update(telemetry.to_message())
    assert offline.status == NO_GAS_PATH_DATA
    # Predict-only: the mean does not move (up to unscented-transform rounding).
    assert offline.mean["turbine_efficiency_delta"] == pytest.approx(
        first.mean["turbine_efficiency_delta"], abs=1e-12
    )
    # The wash re-opens compressor health uncertainty, not turbine health.
    assert offline.std["compressor_flow_delta"] > 5 * first.std["compressor_flow_delta"]
    assert offline.std["turbine_efficiency_delta"] < 1.01 * first.std["turbine_efficiency_delta"]


def test_estimator_accepts_only_contract_telemetry(twin_model) -> None:
    estimator = HealthEstimator(offdesign=twin_model)
    message = {
        "time": "2026-04-01T01:00:00+00:00",
        "asset_id": "TIQ-SIM-6B03-001",
        "seq": 1,
        "status": "running",
        "tags": {"AMB_T": 20.0},
        "degradation": {"fouling_flow": -0.02},
    }
    with pytest.raises(ContractError):
        estimator.update(message)
    message.pop("degradation")
    message["tags"]["FIRING_T"] = 1110.0
    with pytest.raises(ContractError):
        estimator.update(message)


def test_isolation_names_a_sensor_only_when_the_fit_is_clear(twin_model) -> None:
    estimator = HealthEstimator(offdesign=twin_model)
    rng = np.random.default_rng(0)
    # Parity signatures that change with operating point, and a residual made
    # by a +2 K bias on TTXM.
    signatures = rng.normal(size=(48, len(MEASURED_TAGS)))
    ttxm = MEASURED_TAGS.index("TTXM")
    residuals = signatures[:, ttxm] * 2.0 + rng.normal(scale=0.1, size=48)
    alarm = estimator._isolate(residuals, signatures, statistic=9.0)
    assert alarm.suspect == "TTXM"
    assert alarm.bias_estimate == pytest.approx(2.0, abs=0.1)

    # Signatures that do not change with operating point: no suspect named.
    constant = np.tile(signatures[0], (48, 1))
    residuals = constant[:, ttxm] * 2.0 + rng.normal(scale=0.1, size=48)
    assert estimator._isolate(residuals, constant, statistic=9.0).suspect is None


def test_excluded_sensor_is_ignored_until_restored(twin_model) -> None:
    estimator = HealthEstimator(offdesign=twin_model)
    estimator.exclude_sensor("TTXM")
    with pytest.raises(ValueError):
        estimator.exclude_sensor("DWATT")  # an input, not a measurement
    estimator.restore_sensor("TTXM")
    assert estimator._excluded == set()


def test_health_service_routes_acks_and_rows(plant_model, twin_model) -> None:
    sim = _plant(plant_model)
    service = HealthService(HealthEstimator(offdesign=twin_model))
    telemetry, _ = sim.step()
    payload = json.dumps(telemetry.to_message()).encode()
    estimate = service.on_telemetry(payload)
    assert estimate is not None and estimate.status == UPDATED
    rows = estimate.rows("TIQ-SIM-6B03-001")
    assert [row[2] for row in rows] == list(HEALTH_PARAMETERS)
    assert all(row[5] == "ge6b03-ukf-v1" for row in rows)
    assert service.on_telemetry(b"{not json") is None

    before = estimate.std["compressor_flow_delta"]
    service.on_ack(json.dumps({"accepted": True, "command": {"command": "offline_wash"}}).encode())
    after = np.sqrt(service.estimator.ukf.P[0, 0])
    assert after > 5 * before


def test_a_restarted_simulator_starts_the_estimate_again(plant_model, twin_model) -> None:
    service = HealthService(HealthEstimator(offdesign=twin_model))
    sim = _plant(plant_model)
    first = json.dumps(sim.step()[0].to_message()).encode()
    fresh = service.on_telemetry(first)
    for _ in range(3):
        service.on_telemetry(json.dumps(sim.step()[0].to_message()).encode())
    assert service.estimator.ukf.P[0, 0] < fresh.std["compressor_flow_delta"] ** 2

    again = service.on_telemetry(first)  # the same first sample, hours back in simulated time
    assert service.runs == 2
    assert again.mean == pytest.approx(fresh.mean) and again.std == pytest.approx(fresh.std)
    assert service.on_telemetry(first) is None  # delivered twice: ignored


def test_health_service_treats_a_filter_trip_as_a_filter_change(twin_model) -> None:
    class _Advisor:
        def __init__(self):
            self.maintenance = []

        def on_maintenance(self, kind, time):
            self.maintenance.append(kind)

        def update(self, estimate, tags):
            return []

    advisor = _Advisor()
    service = HealthService(HealthEstimator(offdesign=twin_model), advisor=advisor)
    for seq, status in enumerate(("filter_trip", "filter_trip", "running"), start=1):
        message = {
            "time": f"2026-07-01T{seq:02d}:00:00+00:00",
            "asset_id": "TIQ-SIM-6B03-001",
            "seq": seq,
            "status": status,
            "tags": {"AMB_T": 30.0, "AMB_P": 0.995, "FILTER_DP": 5.0},
        }
        service.on_telemetry(json.dumps(message).encode())
    assert advisor.maintenance == ["filter_change"]  # once per trip, not per sample


def test_tracked_rates_are_the_exact_linear_filter(twin_model, monkeypatch) -> None:
    """With a linear model the split filter must equal one Kalman filter on all five states."""

    h = np.array([[140.0, -400.0, -90.0], [9.0, -3.0, -6.0], [-510.0, -430.0, -1390.0], [-0.1, -1.4, -4.6]])
    noise = np.diag([0.8, 0.02, 2.0, 0.01]) ** 2
    config = tracking_config()
    estimator = HealthEstimator(offdesign=twin_model, config=config)
    monkeypatch.setattr(estimator.ukf, "hx", lambda x, inputs: h @ x)
    monkeypatch.setattr(estimator, "_input_sensitivity", lambda inputs: np.zeros((4, 5)))
    monkeypatch.setattr(estimator, "_measurement_covariance", lambda inputs: noise)

    x, p = np.zeros(5), np.diag([0.02**2] * 3 + [config.fouling_rate_std**2] * 2)
    move = np.eye(5)
    q = np.diag([*np.square(config.process_std_per_sqrt_h), *[config.fouling_rate_process_std**2] * 2])
    rng, start = np.random.default_rng(1), datetime(2026, 4, 1, tzinfo=timezone.utc)
    inputs = {"CTIM": 20.0, "AMB_P": 1.0, "FILTER_DP": 5.0, "IGV": 0.0, "DWATT": 40.0}
    for hour in range(60):
        dt = float(hour > 0)
        move[0, 3] = move[1, 4] = dt
        if hour == 30:  # a wash re-opens the compressor states and their rates
            estimator.on_maintenance("offline_wash")
            p[:2], p[:, :2] = 0.0, 0.0
            p[0, 0] = p[1, 1] = config.wash_reset_std**2
            p[3, 3] += config.fouling_rate_std**2
            p[4, 4] += config.fouling_rate_std**2
        x, p = move @ x, move @ p @ move.T + q * max(dt, 1e-6)
        truth = np.array([-3e-5, -2e-5, -1e-6]) * hour
        z = h @ truth + rng.multivariate_normal(np.zeros(4), noise)
        full = np.hstack([h, np.zeros((4, 2))])
        gain = p @ full.T @ np.linalg.inv(full @ p @ full.T + noise)
        x, p = x + gain @ (z - full @ x), (np.eye(5) - gain @ full) @ p
        estimator.update(
            {
                "time": (start + timedelta(hours=hour)).isoformat(),
                "asset_id": "T",
                "seq": hour + 1,
                "status": "running",
                "tags": {**inputs, **dict(zip(MEASURED_TAGS, map(float, z), strict=True))},
            }
        )
        assert np.allclose(estimator.ukf.x, x[:3], atol=1e-9)
        assert np.allclose(list(estimator.fouling_rate_per_h.values()), x[3:], atol=1e-10)
        assert np.allclose(np.diag(estimator.ukf.P), np.diag(p)[:3], rtol=1e-4)
        mean, cov = estimator.fouling_state
        keep = [0, 1, 3, 4]
        assert np.allclose(mean, x[keep], atol=1e-9)
        scale = np.sqrt(np.diag(p))[keep]
        assert np.allclose(cov / np.outer(scale, scale), p[np.ix_(keep, keep)] / np.outer(scale, scale), atol=1e-3)


def test_rates_are_off_by_default_and_stand_still_off_line(twin_model) -> None:
    assert HealthEstimator(offdesign=twin_model).fouling_rate_per_h is None
    estimator = HealthEstimator(offdesign=twin_model, config=tracking_config())
    estimator._rate[:] = -1e-4
    start = datetime(2026, 4, 1, tzinfo=timezone.utc)
    for hour in range(3):
        estimator.update(
            {
                "time": (start + timedelta(hours=hour)).isoformat(),
                "asset_id": "T",
                "seq": hour + 1,
                "status": "offline_wash",
                "tags": {"AMB_T": 20.0, "AMB_P": 1.0, "FILTER_DP": 5.0},
            }
        )
    assert np.allclose(estimator.ukf.x, 0.0)
