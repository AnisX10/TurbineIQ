"""Train the fault finder on development plants, and test it once on new ones.

    python -m turbineiq.validation.fault_finder_check train --work DIR   # plants 8001-8040
    python -m turbineiq.validation.fault_finder_check run --out DIR --plants 9001 ...
    python -m turbineiq.validation.fault_finder_check report --out DIR

Training needs scikit-learn. The rules of the test are in docs/validation/fault-finder/PROTOCOL.md.
"""

from __future__ import annotations

import argparse
import json
import pickle
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np

from turbineiq.engineering.offdesign import Ge6b03OffDesign
from turbineiq.twin.fault_finder import (
    FAULTS,
    FIRST_ALARM_DAY,
    MODEL_PATH,
    FaultModel,
    Patterns,
    features,
    fit_tables,
    offset_prior,
    patterns,
    solve_tables,
)

from .fault_plants import Case, draw_case, plant_curves, plant_model, simulate

FIT_PLANTS, CHECK_PLANTS = range(8001, 8025), range(8025, 8041)
TEST_PLANTS = range(9001, 9031)
FIT_CASES, LEVEL_CASES, CHECK_CASES = 4000, 1600, 1200
FALSE_ALARM_RATE = 0.05  # healthy plant-years with an alarm, used to set every alarm level
FOUND_WITHIN_DAYS = 90
LEVELS = Path("docs/validation/fault-finder/levels.json")
NETWORK = Path("docs/validation/fault-finder/network.json")  # the neural network, a challenger
# A third healthy; vane and exhaust temperature twice as often as the others.
MIX = (None, None, None, None, "vane", "vane", "exhaust_t", "exhaust_t", *FAULTS[2:])

Method = tuple[Callable[[Patterns], np.ndarray], Callable[[Patterns], np.ndarray] | None]


def methods(finder: FaultModel, network: FaultModel) -> dict[str, Method]:
    """Daily alarm score and fault named: the finder (a linear classifier on the patterns), a
    neural network in its place, the largest likelihood ratio alone, and the usual power alarm."""

    def classifier(model: FaultModel) -> Method:
        def logp(p: Patterns):
            return model.log_probabilities(features(p.ratio, p.amount, p.power, p.cycling))

        return lambda p: -logp(p)[:, 0], lambda p: logp(p)[:, 1:].argmax(1)

    return {
        "finder": classifier(finder),
        "network": classifier(network),
        "patterns": (lambda p: p.ratio.max(1), lambda p: p.ratio.argmax(1)),
        "power": (lambda p: np.nan_to_num(p.power, nan=-99.0), None),
    }


def outcome(case: Case, p: Patterns, method: Method, level: float) -> dict:
    score, name = method
    days = np.flatnonzero(score(p)[FIRST_ALARM_DAY:] > level) + FIRST_ALARM_DAY + 1
    row = {"alarm_day": int(days[0]) if len(days) else None, "named": None}
    if len(days) and name is not None:
        row["named"] = FAULTS[int(name(p)[min(days[0] - 1 + 7, len(p.ratio) - 1)])]
    return row


def summarise(rows: list[dict], method: str) -> dict:
    """``rows`` hold the case and, per method, what ``outcome`` returned."""

    healthy = [r for r in rows if r["case"]["fault"] is None]
    out: dict = {
        "healthy_years": len(healthy),
        "healthy_years_with_alarm": sum(r[method]["alarm_day"] is not None for r in healthy),
        "faults": {},
    }
    for fault in FAULTS:
        group = [r for r in rows if r["case"]["fault"] == fault]
        found = [r for r in group if is_found(r, method)]
        delays = [r[method]["alarm_day"] - r["case"]["onset_day"] for r in found]
        out["faults"][fault] = {
            "years": len(group),
            "found": len(found),
            "named_right": sum(r[method]["named"] == fault for r in found),
            "alarm_before_the_fault": sum(
                r[method]["alarm_day"] is not None and r[method]["alarm_day"] < r["case"]["onset_day"] for r in group
            ),
            "median_days_to_find": float(np.median(delays)) if delays else None,
        }
    return out


def is_found(row: dict, method: str) -> bool:
    day, onset = row[method]["alarm_day"], row["case"]["onset_day"]
    return day is not None and 0 <= day - onset <= FOUND_WITHIN_DAYS


# -- training ---------------------------------------------------------------------------------

_CURVES: dict = {}
_PRIOR: list = []


def _start(path: Path) -> None:
    _CURVES.update(pickle.loads(path.read_bytes()))
    _PRIOR.append(offset_prior(_CURVES[None], [_CURVES[k] for k in FIT_PLANTS]))


def _curves(plant: int | None):
    return plant, fit_tables(solve_tables(Ge6b03OffDesign())) if plant is None else plant_curves(plant)


def _patterns(case: Case) -> tuple[Case, Patterns]:
    part, readings, washes = simulate(case, _CURVES[case.plant])
    return case, patterns(_CURVES[None], _PRIOR[0], part, readings, washes)


def _cases(first_seed: int, count: int, plants: range) -> list[Case]:
    rng = np.random.default_rng(first_seed)
    return [
        draw_case(first_seed + i, int(rng.choice(plants)), bool(rng.random() < 0.5), MIX[i % len(MIX)])
        for i in range(count)
    ]


def _level(rows, score) -> float:
    highest = [score(p)[FIRST_ALARM_DAY:].max() for case, p in rows if case.fault is None]
    return float(np.quantile(highest, 1 - FALSE_ALARM_RATE))


def _learning_set(rows, every: int = 4):
    x, y = [], []
    for case, p in rows:
        days = np.arange(FIRST_ALARM_DAY, len(p.ratio), every)
        x.append(features(p.ratio, p.amount, p.power, p.cycling)[days])
        # The first days after the start are left as "no fault": nothing can be seen yet.
        here = 0 if case.fault is None else 1 + FAULTS.index(case.fault)
        y.append(np.where(days >= case.onset_day + 3, here, 0))
    return np.vstack(x), np.concatenate(y)


def train(work: Path, workers: int) -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier

    work.mkdir(parents=True, exist_ok=True)
    table_file = work / "curves.pkl"
    with ProcessPoolExecutor(workers) as pool:
        if not table_file.exists():
            table_file.write_bytes(pickle.dumps(dict(pool.map(_curves, [None, *FIT_PLANTS, *CHECK_PLANTS]))))
    _start(table_file)
    sets = {}
    with ProcessPoolExecutor(workers, initializer=_start, initargs=(table_file,)) as pool:
        for name, seed, count, plants in (
            ("fit", 1_000_000, FIT_CASES, FIT_PLANTS),
            ("level", 1_100_000, LEVEL_CASES, FIT_PLANTS),
            ("check", 1_200_000, CHECK_CASES, CHECK_PLANTS),
        ):
            file = work / f"{name}.pkl"
            if not file.exists():
                file.write_bytes(pickle.dumps(list(pool.map(_patterns, _cases(seed, count, plants), chunksize=10))))
            sets[name] = pickle.loads(file.read_bytes())
            print(name, len(sets[name]), flush=True)

    x, y = _learning_set(sets["fit"])
    mean, scale = x.mean(0), x.std(0) + 1e-9
    fitted = {
        "finder": LogisticRegression(C=0.1, max_iter=300),
        "network": MLPClassifier((32, 16), alpha=1.0, early_stopping=True, max_iter=60, random_state=0),
    }
    models = {}
    for kind, classifier in fitted.items():
        classifier.fit((x - mean) / scale, y)
        if kind == "network":
            weights, biases = classifier.coefs_, classifier.intercepts_
        else:
            weights, biases = [classifier.coef_.T], [classifier.intercept_]
        models[kind] = FaultModel(_CURVES[None], _PRIOR[0], mean, scale, tuple(weights), tuple(biases), 0.0)
    ways = methods(**models)
    levels = {k: _level(sets["level"], score) for k, (score, _) in ways.items()}
    LEVELS.parent.mkdir(parents=True, exist_ok=True)
    for kind, path in (("finder", MODEL_PATH), ("network", NETWORK)):
        replace(models[kind], alarm_level=levels[kind]).save(path)
    LEVELS.write_text(json.dumps(levels, indent=1) + "\n")
    rows = [{"case": asdict(c), **{k: outcome(c, p, ways[k], levels[k]) for k in ways}} for c, p in sets["check"]]
    results = {k: summarise(rows, k) for k in ways}
    (LEVELS.parent / "development.json").write_text(json.dumps(results, indent=1) + "\n")
    print(json.dumps(results, indent=1))


# -- the test ---------------------------------------------------------------------------------


def test_cases() -> list[Case]:
    """Ten plant-years for each of the 30 plants: 3 healthy, 2 vane, 2 exhaust temperature, 3 others."""

    cases = []
    for k, plant in enumerate(TEST_PLANTS):
        others = [f for j, f in enumerate(FAULTS[2:]) if j != k % 4]
        faults = (None, None, None, "vane", "vane", "exhaust_t", "exhaust_t", *others)
        for j, fault in enumerate(faults):
            cases.append(draw_case(plant * 100 + j, plant, (j + k) % 2 == 1, fault))
    return cases


def run_case(case: Case, out: str) -> str:
    path = Path(out) / f"{case.seed}.json"
    if path.exists():
        return path.name
    model, network, levels = FaultModel.load(), FaultModel.load(NETWORK), json.loads(LEVELS.read_text())
    row: dict = {"case": asdict(case)}
    try:
        part, readings, washes = simulate(case, plant_curves(case.plant), plant_model(case.plant))
        p = patterns(model.curves, model.prior, part, readings, washes)
        row["nis"] = p.nis
        row |= {k: outcome(case, p, way, levels[k]) for k, way in methods(model, network).items()}
    except Exception as error:  # noqa: BLE001 - reported, and counted against the finder
        row["error"] = f"{type(error).__name__}: {error}"
        row |= {k: {"alarm_day": None, "named": None} for k in levels}
    path.write_text(json.dumps(row, indent=1) + "\n")
    return path.name


def interval(differences: dict[int, list[float]], draws: int = 10_000) -> list[float]:
    """Mean and 95 % interval, drawing whole plants again."""

    groups = [np.array(v) for v in differences.values()]
    total, count = np.array([g.sum() for g in groups]), np.array([len(g) for g in groups])
    pick = np.random.default_rng(0).integers(len(groups), size=(draws, len(groups)))
    means = total[pick].sum(1) / count[pick].sum(1)
    return [float(total.sum() / count.sum()), *map(float, np.quantile(means, [0.025, 0.975]))]


def report(rows: list[dict]) -> dict:
    out: dict = {k: summarise(rows, k) for k in ("finder", "network", "patterns", "power")}
    out["crashed"] = sum("error" in r for r in rows)

    def compare(faults, one, other, right):
        def good(r, m):
            return is_found(r, m) and (not right or r[m]["named"] == r["case"]["fault"])

        groups: dict[int, list[float]] = {}
        for r in rows:
            if r["case"]["fault"] in faults:
                groups.setdefault(r["case"]["plant"], []).append(float(good(r, one)) - float(good(r, other)))
        return interval(groups)

    main = ("vane", "exhaust_t")
    out["finder_minus_power_found"] = compare(main, "finder", "power", right=False)
    out["finder_minus_patterns_found_and_named"] = compare(FAULTS, "finder", "patterns", right=True)
    out["network_minus_finder_found_and_named"] = compare(FAULTS, "network", "finder", right=True)
    f = out["finder"]
    crashed_healthy = sum("error" in r for r in rows if r["case"]["fault"] is None)
    found = sum(f["faults"][k]["found"] for k in main)
    out["rules"] = {
        "1 false alarms": f["healthy_years_with_alarm"] + crashed_healthy <= 0.15 * f["healthy_years"],
        "2 vane faults found": f["faults"]["vane"]["found"] >= 0.6 * f["faults"]["vane"]["years"],
        "3 named right": found > 0 and sum(f["faults"][k]["named_right"] for k in main) >= 0.8 * found,
        "4 more than the power alarm": out["finder_minus_power_found"][1] > 0,
    }
    out["verdict"] = "pass" if all(out["rules"].values()) else "fail"
    out["classifier_beats_patterns"] = out["finder_minus_patterns_found_and_named"][1] > 0
    out["network_beats_finder"] = out["network_minus_finder_found_and_named"][1] > 0
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("train", "run", "report"))
    parser.add_argument("--work", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--plants", type=int, nargs="+", choices=TEST_PLANTS, default=TEST_PLANTS)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    if args.action == "train":
        train(args.work, args.workers)
    elif args.action == "run":
        args.out.mkdir(parents=True, exist_ok=True)
        cases = [c for c in test_cases() if c.plant in args.plants]
        with ProcessPoolExecutor(args.workers) as pool:
            for name in pool.map(run_case, cases, [str(args.out)] * len(cases)):
                print(name, flush=True)
    else:
        files = sorted(f for f in args.out.glob("*.json") if f.stem.isdigit())
        rows = [json.loads(f.read_text()) for f in files]
        if len(rows) != len(test_cases()):
            raise SystemExit(f"{len(rows)} of {len(test_cases())} plant-years: run the rest first")
        result = report(rows)
        (args.out / "summary.json").write_text(json.dumps(result, indent=1) + "\n")
        print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
