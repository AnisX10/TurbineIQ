from turbineiq.validation.gate4 import ERROR_BAND_PTS
from turbineiq.validation.gate4_tracking import ESTIMATORS, SEEDS, report


def _rows(inside: int, alarms: dict[str, int]):
    rows = []
    for e in ESTIMATORS:
        for i, seed in enumerate(SEEDS):
            size = 0.1 if e == "tracking" and i < inside else 0.5
            rows.append(
                {
                    "seed": seed,
                    "estimator": e,
                    "result": {
                        "max_abs_error_pts": {n: size + i * 1e-3 for n in ERROR_BAND_PTS},
                        "final_error_pts": {n: 0.0 for n in ERROR_BAND_PTS},
                        "false_alarm": i < alarms[e],
                    },
                }
            )
    return rows


def test_the_verdict_needs_enough_plants_and_no_extra_alarms():
    same = {"present": 1, "tracking": 1}
    assert report(_rows(24, same))["verdict"] == "pass"
    assert report(_rows(23, same))["verdict"] == "fail"
    assert report(_rows(30, {"present": 0, "tracking": 1}))["verdict"] == "fail"


def test_no_verdict_with_a_plant_missing_and_a_crash_counts_as_outside():
    rows = _rows(24, {"present": 0, "tracking": 0})
    assert report(rows[1:])["verdict"] is None
    crashed = next(r for r in rows if r["estimator"] == "tracking")
    del crashed["result"]
    crashed["error"] = "RuntimeError"
    assert report(rows)["verdict"] == "fail"
