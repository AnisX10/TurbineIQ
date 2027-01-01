"""Hybrid prediction: the physics model, a small learned correction and an honest range.

    prediction = physics + site correction(weather) + recent level

* **Physics**: whatever the twin's model predicts for the weather (see ``validation/real_data.py``).
* **Site correction**: a linear function of the weather, fitted once on the site's first year of
  physics errors. Linear on purpose: it can be read, and it extrapolates gently. ``correction``
  accepts any model with ``fit`` and ``predict``, so a neural network can be compared with it.
* **Recent level**: the mean remaining error of the last ``window_h`` running hours that were
  already known when the forecast was made. It follows slow drift, whatever its cause.
* **Range**: the quantile of the forecast errors the same method made in the first year. It is
  widened with ``Forecaster.recalibrate`` once later errors are known.

A forecast for hour ``h`` made ``horizon_h`` ahead uses no measurement later than
``h - horizon_h``. It is told the weather at hour ``h``: weather forecast error is not included.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


class LinearCorrection:
    """Least squares on standardised inputs, with an intercept."""

    def fit(self, x, y) -> LinearCorrection:
        x = np.asarray(x, float)
        self.mean_, self.scale_ = x.mean(0), np.where(x.std(0) > 0, x.std(0), 1.0)
        self.coef_, *_ = np.linalg.lstsq(self._design(x), np.asarray(y, float), rcond=None)
        return self

    def predict(self, x) -> np.ndarray:
        return self._design(np.asarray(x, float)) @ self.coef_

    def _design(self, x: np.ndarray) -> np.ndarray:
        return np.c_[np.ones(len(x)), (x - self.mean_) / self.scale_]


def recent_level(hours, errors, horizon_h: float, window_h: float, min_samples: int) -> np.ndarray:
    """Mean error over the window that ends ``horizon_h`` before each hour; 0 with too few samples.

    ``hours`` must not decrease.
    """

    hours, errors = np.asarray(hours, float), np.asarray(errors, float)
    if np.any(np.diff(hours) < 0):
        raise ValueError("hours must be in time order")
    total = np.r_[0.0, np.cumsum(errors)]
    last = np.searchsorted(hours, hours - horizon_h, side="right")
    first = np.searchsorted(hours, hours - horizon_h - window_h, side="left")
    count = last - first
    return np.where(count >= min_samples, (total[last] - total[first]) / np.maximum(count, 1), 0.0)


@dataclass
class Forecaster:
    """One quantity, one horizon."""

    horizon_h: float
    window_h: float = 720.0
    min_samples: int = 20
    coverage: float = 0.9
    correction: object = field(default_factory=LinearCorrection)
    half_width: float | None = None

    def fit(self, hours, weather, measured, physics) -> Forecaster:
        """Learn the correction and the range from the site's first year."""

        error = np.asarray(measured, float) - np.asarray(physics, float)
        self.correction.fit(weather, error)
        prediction = self.predict(hours, weather, measured, physics)
        self.half_width = self._quantile(np.asarray(measured, float) - prediction)
        return self

    def predict(self, hours, weather, measured, physics) -> np.ndarray:
        """Forecast every row from the rows at least ``horizon_h`` older.

        ``measured`` is only read for those older rows. Rows from before the forecast period may
        and should be included, so the first forecasts have a recent level too.
        """

        static = np.asarray(physics, float) + self.correction.predict(weather)
        remaining = np.asarray(measured, float) - static
        return static + recent_level(
            hours, remaining, self.horizon_h, self.window_h, self.min_samples
        )

    def recalibrate(self, hours, errors, window_h: float = 8760.0) -> np.ndarray:
        """Half-width per row from the errors of the last ``window_h`` known at forecast time.

        ``errors`` are measured minus forecast. Falls back to the first-year width until 200
        such errors exist.
        """

        hours, size = np.asarray(hours, float), np.abs(np.asarray(errors, float))
        out = np.full(len(hours), np.nan if self.half_width is None else self.half_width)
        # Once a day is enough: the quantile of a year of errors moves slowly.
        for day in np.unique(hours // 24):
            rows = np.flatnonzero(hours // 24 == day)
            known = hours[rows[0]] - self.horizon_h
            past = size[(hours <= known) & (hours > known - window_h)]
            if len(past) >= 200:
                out[rows] = self._quantile(past)
        return out

    def _quantile(self, errors: np.ndarray) -> float:
        n = len(errors)
        level = min(np.ceil((n + 1) * self.coverage) / n, 1.0)
        return float(np.quantile(np.abs(errors), level))
