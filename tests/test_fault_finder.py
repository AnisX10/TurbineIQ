import json

import numpy as np
import pytest

from turbineiq.twin import fault_finder as ff
from turbineiq.validation import fault_finder_check as check
from turbineiq.validation import fault_plants as fp


@pytest.fixture(scope="module")
def model():
    return ff.FaultModel.load()


def year(model, fault, size, cycling=True, scale=1.0):
    """A plant that is the twin itself, so only the fault is unusual."""

    case = fp.Case(1, 0, cycling, fault, size, 150 if fault else 400, 45, False, 90)
    part, readings, washes = fp.simulate(case, model.curves, scale=scale)
    return case, part, readings, washes


@pytest.mark.parametrize(
    ("fault", "size"),
    [("vane", 3.0), ("exhaust_t", 8.0), ("discharge_t", 5.0), ("discharge_p", 0.25), ("fuel", 0.025), ("output", 0.02)],
)
def test_each_fault_matches_its_own_pattern(model, fault, size):
    case, part, readings, washes = year(model, fault, size, scale=0.2)
    p = ff.patterns(model.curves, model.prior, part, readings, washes)
    before, after = p.ratio[140], p.ratio[175]
    assert before.max() < 12
    assert after.max() > 20 and ff.FAULTS[after.argmax()] == fault
    assert p.amount[175, ff.FAULTS.index(fault)] == pytest.approx(size, rel=0.5)


def test_scatter_of_any_size_rarely_raises_an_alarm(model):
    alarms = 0
    for seed, scale in enumerate([0.7, 1.0, 1.6] * 8):
        case = fp.Case(seed, 0, False, None, 0.0, 400, 45, False, 90)
        part, readings, washes = fp.simulate(case, model.curves, scale=scale)
        p = ff.patterns(model.curves, model.prior, part, readings, washes)
        assert p.nis == pytest.approx(5.0, abs=0.9)
        alarms += ff.find(model, p) is not None
    assert alarms <= 4  # the level is set for 5 % of healthy years, so about 1 of 24


def test_finder_names_a_large_vane_fault(model):
    _, part, readings, washes = year(model, "vane", 4.0)
    found = ff.find(model, ff.patterns(model.curves, model.prior, part, readings, washes))
    assert found is not None and found.fault == "vane" and 150 <= found.day <= 240


def test_linear_plant_agrees_with_the_solved_one(monkeypatch):
    plant, picked = 8030, {400, 1000, 1500}
    solve = fp._solve
    monkeypatch.setattr(fp, "_solve", lambda m, i, *a: solve(m, i, *a) if i in picked else np.full(5, np.nan))
    case, curves = fp.draw_case(5, plant, True, "exhaust_t"), fp.plant_curves(plant)
    solved = fp.simulate(case, curves, fp.plant_model(plant), scale=0.0)[1]
    linear = fp.simulate(case, curves, scale=0.0)[1]
    rows = sorted(picked)
    for tag, tolerance in (("CTD", 1.0), ("CPD", 0.05), ("TTXM", 2.5), ("FUEL_FLOW", 0.01), ("DWATT", 0.3)):
        assert np.allclose(solved[tag][rows], linear[tag][rows], atol=tolerance)


def test_cases_of_the_test_follow_the_protocol():
    cases = check.test_cases()
    faults = [c.fault for c in cases]
    assert len({c.seed for c in cases}) == 300 and {c.plant for c in cases} == set(range(9001, 9031))
    assert (faults.count(None), faults.count("vane"), faults.count("exhaust_t")) == (90, 60, 60)
    assert sum(c.cycling for c in cases) == 150


def _row(plant, fault, finder, patterns=(None, None), onset=100):
    def way(day, named):
        return {"alarm_day": day, "named": named}

    case = {"plant": plant, "fault": fault, "onset_day": onset}
    nothing = way(None, None)
    return {"case": case, "finder": way(*finder), "network": nothing, "patterns": way(*patterns), "power": nothing}


def test_report_applies_the_rules():
    faulty = [_row(k, f, (110, f)) for k in range(5) for f in ff.FAULTS]
    healthy = [_row(k, None, (None, None)) for k in range(5)]
    result = check.report(faulty + healthy)
    assert result["verdict"] == "pass"
    assert result["classifier_beats_patterns"] and not result["network_beats_finder"]
    early = [_row(k, "vane", (90, "vane"), (110, "vane")) for k in range(5)]
    result = check.report(early + healthy)
    assert result["finder"]["faults"]["vane"]["alarm_before_the_fault"] == 5
    assert result["verdict"] == "fail" and not result["classifier_beats_patterns"]


def test_model_file_round_trip(model, tmp_path):
    path = tmp_path / "m.json"
    model.save(path)
    assert json.loads(path.read_text()) == json.loads(ff.MODEL_PATH.read_text())
    x = np.random.default_rng(0).normal(size=(4, len(model.mean)))
    assert np.allclose(np.exp(model.log_probabilities(x)).sum(1), 1.0)
