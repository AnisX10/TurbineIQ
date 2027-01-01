"""Gas-path health estimation from sensor telemetry (Phase 4).

An unscented Kalman filter (filterpy) estimates three health parameters of
the 6B.03 from the bus telemetry only:

* ``compressor_flow_delta``        (fouling: less corrected flow)
* ``compressor_efficiency_delta``  (fouling plus wear)
* ``turbine_efficiency_delta``     (wear)

Its measurement model is the Phase 2 TESPy off-design model, solved at the
measured operating point: compressor inlet temperature, ambient pressure,
inlet filter loss, IGV angle and generator output are inputs; compressor
discharge temperature and pressure, exhaust temperature and fuel flow are the
four measurements compared with the model.

Four measurements for three unknowns leave one degree of analytical
redundancy. The filter uses it to tell sensor drift from degradation:
degradation moves the measurements only in directions the model can explain
with some health change, while a drifting sensor also moves them in the one
direction no health change can produce (the parity direction). A windowed
test on that parity residual raises a sensor alarm. Naming *which* sensor is
drifting needs the parity direction to change with operating point; when it
does not change enough, the alarm says the suspect is unknown rather than
guessing.

The estimator never sees the simulator's hidden truth. It reads telemetry
messages that passed the bus contract, and maintenance events that the twin
itself sent as commands.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from filterpy.kalman import MerweScaledSigmaPoints, UnscentedKalmanFilter

from turbineiq.engineering.offdesign import Ge6b03OffDesign, HealthState
from turbineiq.plant.bus import validate_telemetry
from turbineiq.plant.sensors import TAGS

from .baseline import BaselineModel, fit_baseline, regressor_row

HEALTH_PARAMETERS = (
    "compressor_flow_delta",
    "compressor_efficiency_delta",
    "turbine_efficiency_delta",
)
MEASURED_TAGS = ("CTD", "CPD", "TTXM", "FUEL_FLOW")
INPUT_TAGS = ("CTIM", "AMB_P", "FILTER_DP", "IGV", "DWATT")
MODEL_REV = "ge6b03-ukf-v1"

# Health deltas are kept inside the range the off-design model supports.
_HEALTH_BOUNDS = (-0.25, 0.08)

UPDATED = "updated"
BASELINING = "baselining"
NO_GAS_PATH_DATA = "no_gas_path_data"
SOLVER_FAULT = "solver_fault"

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class EstimatorConfig:
    initial_std: tuple[float, float, float] = (0.02, 0.02, 0.02)
    # Random-walk process noise per square-root hour. Recoverable fouling moves
    # at up to a few 1e-5 per hour; wear far slower.
    process_std_per_sqrt_h: tuple[float, float, float] = (1.5e-4, 1.5e-4, 3e-5)
    # Uncertainty re-opened on compressor health after an offline wash.
    wash_reset_std: float = 0.02
    # Health uncertainty right after a baseline is fitted (health is zero by
    # definition at the reference period).
    baseline_initial_std: float = 0.002
    # Also track how fast the compressor fouls (see ``tracking_config``). Off by default, so the
    # gates and the research test runs keep the filter they were run with.
    track_fouling_rate: bool = False
    # Fouling rates per hour: how well they are known at the start and after a wash, and their
    # random walk per square-root hour.
    fouling_rate_std: float = 4e-5
    fouling_rate_process_std: float = 2e-6
    # Parity test: window length (updates) and alarm threshold (in sigma).
    parity_window: int = 48
    parity_threshold: float = 5.0
    # Count the error of the fitted baseline in the parity test. Without it a healthy plant can
    # raise a sensor alarm, above all in a season the baseline has not seen. The live service
    # turns it on; it is off by default because the gates were run without it.
    parity_counts_baseline_error: bool = False
    # A suspect is named only if its fit is this much better than the next.
    isolation_ratio: float = 0.5
    # Finite-difference steps for input sensitivity, in each tag's unit.
    input_steps: dict[str, float] = field(
        default_factory=lambda: {
            "CTIM": 0.5,
            "AMB_P": 0.002,
            "FILTER_DP": 1.0,
            "IGV": 0.5,
            "DWATT": 0.2,
        }
    )


def tracking_config(**changes) -> EstimatorConfig:
    """Settings of the estimator that tracks the fouling rate.

    A plain random walk lags behind steady fouling and so reports too little of it. With the
    rate as a state the filter follows the trend, and the walk itself can be smaller.
    """

    settings = {"track_fouling_rate": True, "process_std_per_sqrt_h": (0.8e-4, 0.8e-4, 3e-5)}
    return EstimatorConfig(**{**settings, **changes})


@dataclass(frozen=True)
class SensorAlarm:
    statistic: float
    suspect: str | None
    bias_estimate: float | None
    fit_ratio: float | None

    def to_dict(self) -> dict:
        return {
            "statistic": self.statistic,
            "suspect": self.suspect,
            "bias_estimate": self.bias_estimate,
            "fit_ratio": self.fit_ratio,
        }


@dataclass(frozen=True)
class HealthEstimate:
    time: datetime
    status: str
    mean: dict[str, float]
    std: dict[str, float]
    innovation: dict[str, float] | None = None
    parity_statistic: float | None = None
    alarm: SensorAlarm | None = None
    excluded_sensors: tuple[str, ...] = ()
    # What the health deltas are relative to: the model's new-and-clean
    # machine ("model") or a fitted baseline period.
    reference: str = "model"

    @property
    def model_rev(self) -> str:
        return MODEL_REV if self.reference == "model" else f"{MODEL_REV}+{self.reference}"

    def health_state(self, inlet_pressure_loss_mbar: float = 0.0) -> HealthState:
        return HealthState(**self.mean, inlet_pressure_loss_mbar=inlet_pressure_loss_mbar)

    def rows(self, asset_id: str) -> list[tuple]:
        """Rows for the ``health_estimate`` table."""

        return [
            (self.time, asset_id, name, self.mean[name], self.std[name], self.model_rev)
            for name in HEALTH_PARAMETERS
        ]

    def to_dict(self) -> dict:
        return {
            "time": self.time.isoformat(),
            "status": self.status,
            "mean": dict(self.mean),
            "std": dict(self.std),
            "innovation": self.innovation,
            "parity_statistic": self.parity_statistic,
            "alarm": None if self.alarm is None else self.alarm.to_dict(),
            "excluded_sensors": list(self.excluded_sensors),
            "reference": self.reference,
            "model_rev": self.model_rev,
        }


class HealthEstimator:
    """UKF over the TESPy off-design model, fed by bus telemetry."""

    def __init__(
        self,
        offdesign: Ge6b03OffDesign | None = None,
        config: EstimatorConfig | None = None,
        initial_health: tuple[float, float, float] = (0.0, 0.0, 0.0),
        baseline: BaselineModel | None = None,
    ) -> None:
        self.config = config or EstimatorConfig()
        # The twin owns its own model instance; it never shares the plant's.
        self.model = offdesign or Ge6b03OffDesign()
        points = MerweScaledSigmaPoints(n=3, alpha=1.0, beta=2.0, kappa=0.0)
        self.ukf = UnscentedKalmanFilter(
            dim_x=3, dim_z=len(MEASURED_TAGS), dt=1.0, hx=self._hx, fx=_identity, points=points
        )
        self._initial_health = initial_health
        self._last_prediction: dict[str, float] = {}
        self._input_gain: np.ndarray | None = None
        self._excluded: set[str] = set()
        # Parity residual, its signature per sensor and the baseline's regressors, per update.
        self._window: deque[tuple[float, np.ndarray, np.ndarray]] = deque(
            maxlen=self.config.parity_window
        )
        self.restart()
        self.baseline = baseline
        self._baseline_target = 0
        self._baseline_samples: list[tuple[datetime, dict[str, float], np.ndarray]] = []

    def restart(self) -> None:
        """Forget the unit's history: the next sample may carry any time. The baseline stays."""

        self.ukf.x = np.array(self._initial_health, dtype=float)
        self.ukf.P = np.diag(np.square(self.config.initial_std))
        self._reset_rates()
        self._last_prediction = {}
        self._input_gain = None
        self._excluded.clear()
        self._window.clear()
        self._parity_vector: np.ndarray | None = None
        self._last_time: datetime | None = None
        self.alarm: SensorAlarm | None = None
        self._baseline_samples = []

    # -- fouling rates ----------------------------------------------------------

    # The rates of compressor flow and efficiency loss enter the health linearly and no
    # measurement directly. So the unscented filter keeps its three health states, and the two
    # rates are carried beside it by the exact linear equations for the joint covariance.

    def _reset_rates(self) -> None:
        self._rate = np.zeros(2)
        self._rate_p = np.eye(2) * self.config.fouling_rate_std**2
        self._health_rate_p = np.zeros((3, 2))  # covariance of health with the rates

    def _advance_rates(self, hours: float) -> None:
        """Move the health along the estimated fouling rates for ``hours`` of running."""

        step = np.eye(3, 2) * hours
        cross = self._health_rate_p
        self.ukf.x = self.ukf.x + step @ self._rate
        self.ukf.P = self.ukf.P + step @ cross.T + cross @ step.T + step @ self._rate_p @ step.T
        self._health_rate_p = cross + step @ self._rate_p
        self._rate_p = self._rate_p + np.eye(2) * self.config.fouling_rate_process_std**2 * hours

    def _correct_rates(self, x_prior: np.ndarray, p_prior: np.ndarray) -> None:
        """Pass the health correction of a measurement on to the rates."""

        gain = np.linalg.solve(p_prior, self._health_rate_p).T
        self._rate = self._rate + gain @ (self.ukf.x - x_prior)
        self._rate_p = self._rate_p - gain @ (p_prior - self.ukf.P) @ gain.T
        self._health_rate_p = self.ukf.P @ gain.T

    @property
    def fouling_rate_per_h(self) -> dict[str, float] | None:
        """Estimated change of compressor health per running hour; None when not tracked."""

        if not self.config.track_fouling_rate:
            return None
        return dict(zip(HEALTH_PARAMETERS[:2], map(float, self._rate), strict=True))

    @property
    def fouling_state(self) -> tuple[np.ndarray, np.ndarray] | None:
        """Compressor flow and efficiency loss, their two rates per hour, and the covariance of
        these four; the input of ``twin.fouling_forecast``. None when the rate is not tracked."""

        if not self.config.track_fouling_rate:
            return None
        cross = self._health_rate_p[:2]
        mean = np.concatenate([self.ukf.x[:2], self._rate])
        return mean, np.block([[self.ukf.P[:2, :2], cross], [cross.T, self._rate_p]])

    # -- baseline ---------------------------------------------------------------

    @property
    def baselining(self) -> bool:
        return self._baseline_target > 0

    def begin_baseline(self, samples: int = 48) -> None:
        """Treat the next ``samples`` running samples as the reference condition.

        Choose a period with the unit in its reference state (commissioning,
        after an overhaul) and covering the usual load and ambient range.
        Health updates pause while the samples are collected.
        """

        if samples < 8:
            raise ValueError("a baseline needs at least 8 samples")
        self._baseline_target = samples
        self._baseline_samples = []

    # -- events from the twin's own side ---------------------------------------

    def on_maintenance(self, command: str) -> None:
        """React to a maintenance command the twin sent (and the plant accepted)."""

        if command == "offline_wash":
            for i in (0, 1):
                self.ukf.P[i, :] = 0.0
                self.ukf.P[:, i] = 0.0
                self.ukf.P[i, i] = self.config.wash_reset_std**2
            self._health_rate_p[:2] = 0.0
            self._rate_p = self._rate_p + np.eye(2) * self.config.fouling_rate_std**2

    def exclude_sensor(self, tag: str) -> None:
        if tag not in MEASURED_TAGS:
            raise ValueError(f"{tag} is not an estimator measurement")
        self._excluded.add(tag)
        self._window.clear()

    def restore_sensor(self, tag: str) -> None:
        """Call after the instrument was checked or recalibrated."""

        self._excluded.discard(tag)
        self._window.clear()
        self.alarm = None

    # -- main entry -----------------------------------------------------------

    def update(self, message: dict) -> HealthEstimate:
        message = validate_telemetry(message)
        time = datetime.fromisoformat(message["time"])
        tags = message["tags"]
        hours = 0.0 if self._last_time is None else (time - self._last_time).total_seconds() / 3600
        if hours < 0:
            raise ValueError("telemetry is out of order")
        self._last_time = time

        if self.config.track_fouling_rate and not self.baselining and message["status"] == "running":
            self._advance_rates(hours)
        q = np.square(self.config.process_std_per_sqrt_h) * max(hours, 1e-6)
        self.ukf.Q = np.diag(q)
        self.ukf.predict(dt=1.0)

        needed = set(MEASURED_TAGS) | set(INPUT_TAGS)
        if message["status"] != "running" or not needed <= set(tags):
            return self._estimate(time, NO_GAS_PATH_DATA)

        inputs = {tag: float(tags[tag]) for tag in INPUT_TAGS}
        z = np.array([tags[tag] for tag in MEASURED_TAGS], dtype=float)
        if self.baselining:
            return self._collect_baseline(time, inputs, z)
        x_prior, p_prior = self.ukf.x.copy(), self.ukf.P.copy()
        try:
            if self._input_gain is None:
                self._input_gain = self._input_sensitivity(inputs)
            R = self._measurement_covariance(inputs)
            self.ukf.update(z, R=R, inputs=inputs)
        except RuntimeError:
            _log.warning(
                "health update skipped: off-design solve failed at %s", time, exc_info=True
            )
            self.ukf.x, self.ukf.P = x_prior, p_prior
            return self._estimate(time, SOLVER_FAULT)
        if self.config.track_fouling_rate:
            self._correct_rates(x_prior, p_prior)
        self.ukf.x = np.clip(self.ukf.x, *_HEALTH_BOUNDS)
        self._last_prediction = dict(
            zip(MEASURED_TAGS, map(float, self.ukf.sigmas_h.T @ self.ukf.Wm), strict=True)
        )

        innovation = dict(zip(MEASURED_TAGS, map(float, self.ukf.y), strict=True))
        statistic = self._parity_test(R, p_prior, inputs)
        return self._estimate(time, UPDATED, innovation, statistic)

    # -- filter internals -------------------------------------------------------

    def _collect_baseline(
        self, time: datetime, inputs: dict[str, float], z: np.ndarray
    ) -> HealthEstimate:
        try:
            reference = self._model_prediction(np.zeros(3), inputs)
        except RuntimeError:
            return self._estimate(time, SOLVER_FAULT)
        self._baseline_samples.append((time, inputs, z - reference))
        if len(self._baseline_samples) < self._baseline_target:
            return self._estimate(time, BASELINING)
        times, inputs_list, residuals = zip(*self._baseline_samples, strict=True)
        self.baseline = fit_baseline(MEASURED_TAGS, list(inputs_list), list(residuals), list(times))
        self._baseline_target = 0
        self._baseline_samples = []
        # Health is zero at the reference period by definition.
        self.ukf.x = np.zeros(3)
        self.ukf.P = np.diag(np.full(3, self.config.baseline_initial_std**2))
        self._reset_rates()
        self._input_gain = None
        self._window.clear()
        self._parity_vector = None
        self.alarm = None
        return self._estimate(time, UPDATED)

    def _hx(self, x: np.ndarray, inputs: dict[str, float]) -> np.ndarray:
        prediction = self._model_prediction(x, inputs)
        if self.baseline is not None:
            prediction = prediction + self.baseline.offset(inputs)
        return prediction

    def _model_prediction(self, x: np.ndarray, inputs: dict[str, float]) -> np.ndarray:
        lo, hi = _HEALTH_BOUNDS
        health = HealthState(
            compressor_flow_delta=float(np.clip(x[0], lo, hi)),
            compressor_efficiency_delta=float(np.clip(x[1], lo, hi)),
            turbine_efficiency_delta=float(np.clip(x[2], lo, hi)),
            inlet_pressure_loss_mbar=float(np.clip(inputs["FILTER_DP"], 0.0, 99.0)),
        )
        self.model.apply_health(health)
        state = self.model.solve(
            inputs["CTIM"],
            inputs["AMB_P"],
            igv_closure_deg=max(inputs["IGV"], 0.0),
            net_output_mw=inputs["DWATT"],
        )
        p = state.point
        return np.array(
            [
                p.compressor_discharge_temperature_c,
                p.compressor_discharge_pressure_bar,
                p.exhaust_temperature_c,
                p.fuel_mass_flow_kg_s,
            ]
        )

    def _input_sensitivity(self, inputs: dict[str, float]) -> np.ndarray:
        """d(measurements)/d(inputs) at the current health, by central differences."""

        x = self.ukf.x
        columns = []
        for tag in INPUT_TAGS:
            step = self.config.input_steps[tag]
            up = dict(inputs, **{tag: inputs[tag] + step})
            down = dict(inputs, **{tag: inputs[tag] - step})
            if tag == "IGV" and down["IGV"] < 0:
                down["IGV"], up["IGV"] = 0.0, 2 * step
            columns.append((self._hx(x, up) - self._hx(x, down)) / (up[tag] - down[tag]))
        return np.column_stack(columns)

    def _measurement_covariance(self, inputs: dict[str, float]) -> np.ndarray:
        """Sensor noise plus the effect of noisy inputs on the model prediction."""

        input_var = np.array([_tag_variance(tag, inputs[tag]) for tag in INPUT_TAGS])
        R = self._input_gain @ np.diag(input_var) @ self._input_gain.T
        for i, tag in enumerate(MEASURED_TAGS):
            R[i, i] += self._sensor_variance(tag)
            if tag in self._excluded:
                R[i, i] += 1e8
        return R

    def _sensor_variance(self, tag: str) -> float:
        spec = TAGS[tag]
        if not spec.relative:
            return spec.noise_std**2
        scale = self._last_prediction.get(tag, _NOMINAL[tag])
        return (spec.noise_std * scale) ** 2

    def _parity_test(
        self, R: np.ndarray, p_prior: np.ndarray, inputs: dict[str, float]
    ) -> float | None:
        if self._excluded:
            return None
        # Statistical linearisation of the measurement model from the sigma points.
        w = self.ukf.Wc
        dx = self.ukf.sigmas_f - self.ukf.x_prior
        dz = self.ukf.sigmas_h - self.ukf.sigmas_h.T @ self.ukf.Wm
        pxz = (w[:, None] * dx).T @ dz
        H = pxz.T @ np.linalg.inv(p_prior)

        L = np.linalg.cholesky(R)
        W = np.linalg.inv(L)  # whitening: W R W^T = I
        u, _, _ = np.linalg.svd(W @ H)
        parity = u[:, -1]
        if self._parity_vector is not None and parity @ self._parity_vector < 0:
            parity = -parity
        self._parity_vector = parity
        residual = float(parity @ W @ self.ukf.y)  # ~ N(0, 1) without a sensor fault
        signature = parity @ W  # residual per unit bias of each sensor
        self._window.append((residual, signature, regressor_row(inputs)))
        if len(self._window) < self._window.maxlen:
            return None

        statistic = self._window_statistic()
        if abs(statistic) > self.config.parity_threshold:
            residuals = np.array([r for r, _, _ in self._window])
            signatures = np.array([s for _, s, _ in self._window])
            self.alarm = self._isolate(residuals, signatures, statistic)
            if self.alarm.suspect is not None:
                self.exclude_sensor(self.alarm.suspect)
        return statistic

    def _window_statistic(self) -> float:
        """Sum of the parity residuals in the window, in standard deviations of that sum."""

        total = sum(residual for residual, _, _ in self._window)
        variance = float(len(self._window))  # each residual is about N(0, 1)
        if self.config.parity_counts_baseline_error and self.baseline is not None:
            variance += self.baseline.fit_variance(np.array([row for _, _, row in self._window]))
        return float(total / math.sqrt(variance))

    def _isolate(
        self, residuals: np.ndarray, signatures: np.ndarray, statistic: float
    ) -> SensorAlarm:
        """Fit a constant bias on each sensor in turn; name the clear winner."""

        fits = []
        for j, tag in enumerate(MEASURED_TAGS):
            c = signatures[:, j]
            denom = float(c @ c)
            if denom <= 0:
                continue
            bias = float(c @ residuals) / denom
            error = float(np.sum((residuals - c * bias) ** 2))
            fits.append((error, tag, bias))
        fits.sort()
        if len(fits) < 2 or fits[1][0] <= 0:
            return SensorAlarm(statistic, None, None, None)
        ratio = fits[0][0] / fits[1][0]
        if ratio <= self.config.isolation_ratio:
            return SensorAlarm(statistic, fits[0][1], fits[0][2], ratio)
        return SensorAlarm(statistic, None, None, ratio)

    def _estimate(
        self,
        time: datetime,
        status: str,
        innovation: dict[str, float] | None = None,
        statistic: float | None = None,
    ) -> HealthEstimate:
        std = np.sqrt(np.clip(np.diag(self.ukf.P), 0.0, None))
        return HealthEstimate(
            time=time,
            status=status,
            mean=dict(zip(HEALTH_PARAMETERS, map(float, self.ukf.x), strict=True)),
            std=dict(zip(HEALTH_PARAMETERS, map(float, std), strict=True)),
            innovation=innovation,
            parity_statistic=statistic,
            alarm=self.alarm,
            excluded_sensors=tuple(sorted(self._excluded)),
            reference="model" if self.baseline is None else self.baseline.label,
        )


# Typical values used to scale relative noise before the first prediction.
_NOMINAL = {"FUEL_FLOW": 2.6, "DWATT": 45.0}


def _identity(x: np.ndarray, dt: float) -> np.ndarray:
    return x


def _tag_variance(tag: str, value: float | None) -> float:
    spec = TAGS[tag]
    if spec.relative:
        scale = abs(value) if value is not None else _NOMINAL.get(tag, 1.0)
        return (spec.noise_std * scale) ** 2
    return spec.noise_std**2
