import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from turbineiq.plant.sensors import SensorModel
from turbineiq.plant.simulator import PlantSimulator
from turbineiq.twin.baseline import REGRESSORS, BaselineModel, fit_baseline, regressor_row
from turbineiq.twin.estimator import BASELINING, MEASURED_TAGS, UPDATED, HealthEstimator
from turbineiq.twin.health_service import HealthService

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")


def _inputs(rng):
    return {
        "CTIM": float(rng.uniform(0, 45)),
        "DWATT": float(rng.uniform(25, 48)),
        "IGV": float(rng.uniform(0, 20)),
        "AMB_P": 0.995,
        "FILTER_DP": 8.0,
    }


def test_fit_recovers_operating_point_dependent_offsets() -> None:
    rng = np.random.default_rng(1)
    true = np.array(
        [
            [3.0, 0.5, -0.2, 0.1],  # CTD
            [0.05, 0.0, 0.01, 0.0],  # CPD
            [-4.0, 1.0, 0.0, 0.5],  # TTXM
            [0.01, 0.0, 0.002, 0.0],  # FUEL_FLOW
        ]
    )
    inputs = [_inputs(rng) for _ in range(200)]
    residuals = [true @ regressor_row(u) + rng.normal(scale=0.01, size=4) for u in inputs]
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    times = [start + timedelta(hours=i) for i in range(200)]
    model = fit_baseline(MEASURED_TAGS, inputs, residuals, times)
    assert np.allclose(np.asarray(model.coefficients), true, atol=0.02)
    assert model.samples == 200 and model.end == times[-1]

    probe = _inputs(rng)
    assert np.allclose(model.offset(probe), true @ regressor_row(probe), atol=0.05)


def test_baseline_round_trips_and_refuses_other_regressors(tmp_path) -> None:
    rng = np.random.default_rng(2)
    inputs = [_inputs(rng) for _ in range(20)]
    residuals = [np.ones(4) for _ in inputs]
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    model = fit_baseline(
        MEASURED_TAGS, inputs, residuals, [start + timedelta(hours=i) for i in range(20)]
    )
    path = tmp_path / "baseline.json"
    model.save(path)
    assert BaselineModel.load(path) == model

    payload = json.loads(path.read_text())
    payload["regressors"] = list(REGRESSORS[:-1])
    with pytest.raises(ValueError):
        BaselineModel.from_dict(payload)
    with pytest.raises(ValueError):
        fit_baseline(MEASURED_TAGS, inputs[:3], residuals[:3], [start] * 3)


def test_fit_variance_is_the_error_the_fit_really_makes(tmp_path) -> None:
    """Many baselines of the same healthy unit: how far apart are their offsets, summed over a window?"""

    rng = np.random.default_rng(3)
    inputs = [{**_inputs(rng), "CTIM": float(rng.uniform(4, 16))} for _ in range(48)]  # winter
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    times = [start + timedelta(hours=i) for i in range(48)]
    models = [fit_baseline(MEASURED_TAGS, inputs, list(rng.normal(size=(48, 4))), times) for _ in range(400)]

    def window(ctim: float) -> np.ndarray:
        return np.array([regressor_row({**u, "CTIM": ctim}) for u in inputs])

    for ctim in (10.0, 40.0):
        rows = window(ctim)
        sums = [float(np.sum(rows @ np.asarray(m.coefficients).T, axis=0)[0]) for m in models]
        assert np.std(sums) == pytest.approx(np.sqrt(models[0].fit_variance(rows)), rel=0.1)
    # Summer is far outside what the fit has seen.
    assert models[0].fit_variance(window(40.0)) > 10 * models[0].fit_variance(window(10.0))

    # A baseline saved before the covariance was kept still loads, and adds nothing.
    old = models[0].to_dict()
    del old["fit_covariance"]
    assert BaselineModel.from_dict(old).fit_variance(window(40.0)) == 0.0


@pytest.fixture(scope="module")
def mismatched_plant_model():
    from turbineiq.engineering.ge6b03 import ModelAssumptions
    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    return Ge6b03OffDesign(assumptions=ModelAssumptions(compressor_isentropic_efficiency=0.88))


@pytest.fixture(scope="module")
def twin_model():
    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    return Ge6b03OffDesign()


def _plant(model):
    return PlantSimulator(
        offdesign=model,
        start=datetime(2026, 4, 1, tzinfo=timezone.utc),
        step_minutes=60,
        seed=9,
        sensors=SensorModel(seed=9),
    )


def _run(sim, consumer, hours):
    estimate = None
    for hour in range(1, hours + 1):
        if hour % 12 == 4:
            sim.handle_command({"command": "load_setpoint", "mw": 32})
        elif hour % 12 == 9:
            sim.handle_command({"command": "base_load"})
        telemetry, _ = sim.step()
        estimate = consumer(telemetry.to_message())
    return estimate


def test_baseline_removes_model_mismatch_offset(mismatched_plant_model, twin_model, tmp_path):
    # Without a baseline, the model difference reads as a health loss or gain.
    plain = HealthEstimator(offdesign=twin_model)
    estimate = _run(_plant(mismatched_plant_model), plain.update, 10)
    assert abs(estimate.mean["compressor_efficiency_delta"]) > 0.01
    assert estimate.reference == "model"

    # With a baseline learnt over the first 16 samples, health is relative to
    # that period and the offset is gone.
    path = tmp_path / "TIQ.json"
    service = HealthService(HealthEstimator(offdesign=twin_model), baseline_path=path)
    assert "learning" in service.start(baseline_samples=16)
    sim = _plant(mismatched_plant_model)
    first = _run(sim, lambda m: service.on_telemetry(json.dumps(m).encode()), 15)
    assert first.status == BASELINING
    estimate = _run(sim, lambda m: service.on_telemetry(json.dumps(m).encode()), 10)
    assert estimate.status == UPDATED
    assert estimate.reference.startswith("baseline-")
    assert estimate.model_rev.startswith("ge6b03-ukf-v1+baseline-")
    for name, value in estimate.mean.items():
        assert abs(value) < 0.003, (name, value)
    assert estimate.alarm is None

    # The fitted baseline was saved and is reused on the next start.
    assert path.exists()
    restarted = HealthService(HealthEstimator(offdesign=twin_model), baseline_path=path)
    assert restarted.start().startswith("loaded baseline-")
    assert "learning" in restarted.start(rebaseline=True)
