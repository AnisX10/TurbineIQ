"""Gate 4 on ten simulated plants that differ from the twin in several ways.

    python -m turbineiq.validation.gate4_plants --out DIR [--workers 4] [--hours 336]

Gate 4 (``gate4.py``) checks one plant, one noise seed and one kind of model error.
This check repeats it on ten plants. Written down before the full
run (only an 80 h trial of plant 501 was made first, to check that the script works):

* Plants: seeds 501 to 510, used nowhere else in the project.
* Each plant draws its own compressor efficiency, compressor map shape, combustor
  pressure loss, combustor heat loss, fouling depth, fouling speed and wash recovery,
  uniformly in ``RANGES``. The twin keeps its default model and is told none of this.
  The plant is still calibrated to the catalog rating, as the twin is.
* Arm ``matched``: the same fouling draws and noise, but the plant uses the twin's own
  model. It separates noise from model error.
* Arm ``mismatch``: the plant uses its own model.
* Score: the largest and RMS error of each health delta, as in gate 4, with the same
  band (0.3 / 0.3 / 0.2 points) and the same scored hours.
* Reported whatever the outcome: how many plants stay inside the band in each arm, the
  spread of the errors, and any false sensor alarm. No plant is dropped or redrawn.

The ranges are assumptions about how wrong a catalog-calibrated model can be, not
measured differences between units. The plant and the twin still share the same
equations, so this does not test a wrong model structure.
"""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

import numpy as np

from turbineiq.engineering.ge6b03 import ModelAssumptions
from turbineiq.plant.degradation import DegradationRates
from turbineiq.twin.estimator import EstimatorConfig

from .gate4 import run_scenario

SEEDS = tuple(range(501, 511))
ARMS = ("matched", "mismatch")
RANGES = {
    "compressor_isentropic_efficiency": (0.84, 0.88),
    "speed_flow_sensitivity": (0.45, 0.65),
    "combustor_pressure_ratio": (0.955, 0.98),
    "combustor_heat_efficiency": (0.98, 0.998),
    "fouling_flow_asymptote": (-0.06, -0.02),
    "fouling_efficiency_asymptote": (-0.04, -0.015),
    "fouling_time_constant_h": (200.0, 500.0),
    "wash_residual_fraction": (0.05, 0.40),
}
MODEL_KEYS = tuple(ModelAssumptions.__dataclass_fields__)


def draw_plant(seed: int) -> dict[str, float]:
    # A stream of its own, so the draws do not share numbers with the sensor noise.
    rng = np.random.default_rng([seed, 4])
    return {name: float(rng.uniform(*bounds)) for name, bounds in RANGES.items()}


def run_plant(
    seed: int, arm: str, hours: int = 336, estimator_config: EstimatorConfig | None = None
) -> dict:
    started = time.time()
    plant = draw_plant(seed)
    assumptions = ModelAssumptions(**{k: v for k, v in plant.items() if k in MODEL_KEYS})
    rates = DegradationRates(**{k: v for k, v in plant.items() if k not in MODEL_KEYS})
    row = {"seed": seed, "arm": arm, "plant": plant}
    try:
        result = run_scenario(
            "degradation_wash",
            hours=hours,
            seed=seed,
            plant_assumptions=assumptions if arm == "mismatch" else None,
            fouled_rates=rates,
            estimator_config=estimator_config,
        )
        row["result"] = asdict(result)
    except Exception as error:  # noqa: BLE001 - a failed plant is reported, not dropped
        row["error"] = f"{type(error).__name__}: {error}"
    row["seconds"] = round(time.time() - started)
    return row


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seeds", type=int, nargs="+", choices=SEEDS, default=SEEDS)
    parser.add_argument("--hours", type=int, default=336)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(run_plant, s, a, args.hours) for s in args.seeds for a in ARMS]
        for job in as_completed(jobs):
            row = job.result()
            name = f"{row['seed']}-{row['arm']}.json"
            (args.out / name).write_text(json.dumps(row, indent=1) + "\n")
            outcome = row.get("error") or row["result"]["max_abs_error_pts"]
            print(name, row["seconds"], outcome, flush=True)


if __name__ == "__main__":
    main()
