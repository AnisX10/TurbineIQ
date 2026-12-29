"""Measurement baseline: absorb model-versus-machine differences.

No model matches a real unit exactly. If the twin's model under-predicts
discharge temperature by 3 K at every operating point, the estimator will
read that as a compressor efficiency loss that was never there. The Phase 4
gate showed this: a 2-point difference in assumed compressor efficiency
became a 2.4-point offset in estimated health.

The baseline fixes this the way performance engineers do. Over a reference
period (commissioning, or after an overhaul) the unit is taken as the
reference condition, and the residual between each measurement and the model
at reference health is fitted as a smooth function of the operating point:

    offset(tag) = a0 + a1*(CTIM-15)/10 + a2*(DWATT-40)/10 + a3*IGV/10

From then on the estimator adds this offset to the model prediction, so
health is reported *relative to the reference period*, not to the model's
idealised new-and-clean machine. Wear before the reference period is not
visible; that is the price of removing model error.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

REGRESSORS = ("constant", "CTIM", "DWATT", "IGV")
# Light ridge penalty on the slope terms only, in scaled units.
RIDGE = 1e-2


def regressor_row(inputs: dict[str, float]) -> np.ndarray:
    return np.array(
        [
            1.0,
            (inputs["CTIM"] - 15.0) / 10.0,
            (inputs["DWATT"] - 40.0) / 10.0,
            inputs["IGV"] / 10.0,
        ]
    )


@dataclass(frozen=True)
class BaselineModel:
    tags: tuple[str, ...]
    coefficients: tuple[tuple[float, ...], ...]  # one row per tag
    residual_std: tuple[float, ...]
    samples: int
    start: datetime
    end: datetime
    # Covariance of the fitted coefficients for a tag with unit measurement noise. None in
    # baselines saved before it was kept.
    fit_covariance: tuple[tuple[float, ...], ...] | None = None

    @property
    def label(self) -> str:
        return f"baseline-{self.end.strftime('%Y%m%dT%H%MZ')}"

    def offset(self, inputs: dict[str, float]) -> np.ndarray:
        return np.asarray(self.coefficients) @ regressor_row(inputs)

    def fit_variance(self, rows: np.ndarray) -> float:
        """Variance the fit's own error adds to the sum of one tag's residuals at ``rows``
        (one regressor row per sample), in units of its measurement noise variance.

        The error is the same function of the operating point for every sample, so it adds up
        instead of averaging out, and grows away from the conditions the fit has seen.
        """

        if self.fit_covariance is None:
            return 0.0
        total = np.sum(rows, axis=0)
        return float(total @ np.asarray(self.fit_covariance) @ total)

    def to_dict(self) -> dict:
        payload = {
            "tags": list(self.tags),
            "regressors": list(REGRESSORS),
            "coefficients": [list(row) for row in self.coefficients],
            "residual_std": list(self.residual_std),
            "samples": self.samples,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
        }
        if self.fit_covariance is not None:
            payload["fit_covariance"] = [list(row) for row in self.fit_covariance]
        return payload

    @classmethod
    def from_dict(cls, payload: dict) -> BaselineModel:
        if tuple(payload.get("regressors", ())) != REGRESSORS:
            raise ValueError("baseline was fitted with different regressors")
        covariance = payload.get("fit_covariance")
        return cls(
            tags=tuple(payload["tags"]),
            coefficients=tuple(tuple(float(v) for v in row) for row in payload["coefficients"]),
            residual_std=tuple(float(v) for v in payload["residual_std"]),
            samples=int(payload["samples"]),
            start=datetime.fromisoformat(payload["start"]),
            end=datetime.fromisoformat(payload["end"]),
            fit_covariance=None
            if covariance is None
            else tuple(tuple(float(v) for v in row) for row in covariance),
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> BaselineModel:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))


def fit_baseline(
    tags: tuple[str, ...],
    inputs: list[dict[str, float]],
    residuals: list[np.ndarray],
    times: list[datetime],
) -> BaselineModel:
    """Least-squares fit of the residual model, one regression per tag."""

    if len(inputs) < 2 * len(REGRESSORS):
        raise ValueError("not enough reference samples to fit a baseline")
    X = np.vstack([regressor_row(u) for u in inputs])
    Y = np.vstack(residuals)
    penalty = RIDGE * len(X) * np.diag([0.0, 1.0, 1.0, 1.0])
    coefficients = np.linalg.solve(X.T @ X + penalty, X.T @ Y).T
    fitted = X @ coefficients.T
    dof = max(len(X) - len(REGRESSORS), 1)
    residual_std = np.sqrt(np.sum((Y - fitted) ** 2, axis=0) / dof)
    solve = np.linalg.inv(X.T @ X + penalty)
    covariance = solve @ X.T @ X @ solve
    return BaselineModel(
        tags=tags,
        coefficients=tuple(tuple(map(float, row)) for row in coefficients),
        residual_std=tuple(map(float, residual_std)),
        samples=len(X),
        start=min(times),
        end=max(times),
        fit_covariance=tuple(tuple(map(float, row)) for row in covariance),
    )
