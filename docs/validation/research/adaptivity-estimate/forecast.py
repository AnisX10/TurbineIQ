"""Forecast of the adaptivity test on development seeds 411 to 430 (ADAPTIVITY_PROTOCOL.md, "The last round").

    python docs/validation/research/adaptivity-estimate/forecast.py pick
    python docs/validation/research/adaptivity-estimate/forecast.py read <the round's runs.jsonl>

``pick`` chooses calendars A and B with the reduced model, from its runs of the nominal tuning
seeds, and writes forecast_calendars.json. It was run and committed before the last round
started. ``read`` compares the full-simulator twins with those calendars and changes nothing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from reduced_model import INTERVALS, Plant, show, value

from turbineiq.twin.advisor import Economics
from turbineiq.validation.adaptivity import NOMINAL_TUNING_SEEDS, RULE_SEEDS, check_run
from turbineiq.validation.gate5 import DRAWN, ENVIRONMENTS, PolicyResult, drawn_conditions

PICKS = Path(__file__).with_name("forecast_calendars.json")


def pick() -> dict:
    out: dict = {}
    for environment in ENVIRONMENTS:
        tuning = [{d: plant.calendar(d) for d in INTERVALS} for plant in
                  (Plant(environment, seed) for seed in NOMINAL_TUNING_SEEDS)]

        def best(prices: Economics, tuning=tuning) -> str:
            scores = {days: sum(value(plant[days], prices) for plant in tuning) for days in INTERVALS}
            return f"calendar_{max(scores, key=scores.get)}d"

        out[environment] = {
            "A": best(Economics()),
            "B": {str(s): best(Economics(**drawn_conditions(s).economics)) for s in RULE_SEEDS},
        }
    return out


def read(path: Path) -> None:
    picks = json.loads(PICKS.read_text(encoding="utf-8"))
    runs = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        run = PolicyResult(**json.loads(line))
        if run.stress == DRAWN:
            check_run(run, DRAWN, run.whole_cycle)
            runs[run.policy, run.environment, run.whole_cycle, run.seed] = run.score_usd
    print("USD thousand a year, drawn conditions, twin minus calendar; +/- is the 95 % t half-width over plants")
    for name in ("split rule", "old settings"):
        positive = 0
        for environment in ENVIRONMENTS:
            # On a cycling unit the split rule is the old one, so the old runs stand for both.
            split = name == "split rule" and environment != "daily_cycle"
            row = picks[environment]
            print(f"{name}, {environment}")
            for baseline in "AB":
                gains = [
                    runs["twin", environment, split, s]
                    - runs[row["A"] if baseline == "A" else row["B"][str(s)], environment, False, s]
                    for s in RULE_SEEDS
                ]
                show(f"against {baseline}", gains)
            positive += sum(gains) > 0
        print(f"{name}: mean over B positive in {positive} of 3 load patterns")


if __name__ == "__main__":
    if sys.argv[1] == "pick":
        PICKS.write_text(json.dumps(pick(), indent=1) + "\n", encoding="utf-8")
    else:
        read(Path(sys.argv[2]))
