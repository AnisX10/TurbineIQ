import numpy as np
import pandas as pd
import pytest

from turbineiq.engineering.offdesign import (
    BASE_LOAD,
    FIRING_REDUCTION,
    IGV_CONTROL,
    Ge6b03OffDesign,
)
from turbineiq.validation.uci551 import (
    COLUMNS,
    base_load_subset,
    binned_trend,
    load_uci551,
    model_trend,
    trend_from_points,
)

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")


@pytest.fixture(scope="module")
def model() -> Ge6b03OffDesign:
    return Ge6b03OffDesign()


def test_offdesign_reproduces_design_point_at_iso(model) -> None:
    state = model.base_load(15.0)
    assert state.mode == BASE_LOAD
    assert state.point.net_output_mw == pytest.approx(45.0, rel=1e-3)
    assert state.point.exhaust_temperature_c == pytest.approx(561.0, abs=0.5)
    assert state.pressure_ratio == pytest.approx(12.8, rel=1e-3)
    assert state.igv_closure_deg == pytest.approx(0.0)


def test_base_load_ambient_trends_have_physical_shape(model) -> None:
    trend, table = model_trend([-6.0, 5.0, 15.0, 25.0, 33.0, 45.0], offdesign=model)
    # Output and pressure ratio fall, exhaust temperature rises with ambient.
    assert np.all(np.diff(table["power_mw"]) < 0)
    assert np.all(np.diff(table["exhaust_c"]) > 0)
    assert np.all(np.diff(table["cdp_bar"]) < 0)
    # Typical heavy-duty derate band; the cold side must not flatten (the
    # TESPy default efficiency map made it about -0.2 %/K).
    assert -1.0 < trend.warm_power_pct_per_k < -0.5
    assert -1.0 < trend.cold_power_pct_per_k < -0.5
    assert 0.3 < trend.exhaust_temperature_k_per_k < 1.0


def test_part_load_closes_igvs_first_then_reduces_firing(model) -> None:
    base = model.base_load(15.0)
    igv = model.dispatch(35.0, 15.0)
    assert igv.mode == IGV_CONTROL
    assert igv.point.net_output_mw == pytest.approx(35.0, rel=1e-4)
    assert 0 < igv.igv_closure_deg < model.limits.max_igv_closure_deg
    assert igv.point.exhaust_temperature_c == pytest.approx(
        base.point.exhaust_temperature_c, abs=0.5
    )
    assert igv.point.firing_temperature_c < model.limits.firing_temperature_limit_c

    deep = model.dispatch(20.0, 15.0)
    assert deep.mode == FIRING_REDUCTION
    assert deep.point.net_output_mw == pytest.approx(20.0, rel=1e-3)
    assert deep.igv_closure_deg == pytest.approx(model.limits.max_igv_closure_deg)
    assert deep.point.firing_temperature_c < igv.point.firing_temperature_c
    # Part load costs efficiency.
    assert (
        base.point.net_efficiency_lhv
        > igv.point.net_efficiency_lhv
        > deep.point.net_efficiency_lhv
    )


def test_demand_above_base_load_is_capped_and_flagged(model) -> None:
    state = model.dispatch(60.0, 15.0)
    assert state.mode == BASE_LOAD
    assert state.demand_met is False
    assert state.point.net_output_mw == pytest.approx(45.0, rel=1e-3)


def test_demand_below_turndown_is_rejected(model) -> None:
    with pytest.raises(ValueError, match="turndown"):
        model.dispatch(8.0, 15.0)


def test_solve_requires_exactly_two_specifications(model) -> None:
    with pytest.raises(ValueError):
        model.solve(15.0, igv_closure_deg=0.0)
    with pytest.raises(ValueError):
        model.solve(15.0, igv_closure_deg=0.0, firing_temperature_c=1000.0, net_output_mw=30.0)


def _synthetic_uci_frame(rows: int = 200) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    ambient = rng.uniform(-5, 33, rows)
    return pd.DataFrame(
        {
            "AT": ambient,
            "AP": 1013.0,
            "AH": 60.0,
            "AFDP": 4.0,
            "GTEP": 30.0,
            "TIT": np.where(np.arange(rows) % 4 == 0, 1050.0, 1100.0),
            "TAT": 540.0 + 0.5 * (ambient - 15),
            "TEY": 160.0 * (1 - 0.006 * (ambient - 15)),
            "CDP": 13.5 * (1 - 0.003 * (ambient - 15)),
            "CO": 2.0,
            "NOX": 60.0,
        }
    )


def test_uci_loader_handles_header_and_headerless_files(tmp_path) -> None:
    frame = _synthetic_uci_frame(40)
    frame.to_csv(tmp_path / "gt_2011.csv", index=False)
    frame.to_csv(tmp_path / "gt_2012.csv", index=False, header=False)
    loaded = load_uci551(tmp_path)
    assert len(loaded) == 80
    assert set(COLUMNS) <= set(loaded.columns)
    assert set(loaded["source_file"]) == {"gt_2011.csv", "gt_2012.csv"}


def test_trend_extraction_recovers_known_slopes() -> None:
    table = binned_trend(base_load_subset(_synthetic_uci_frame()))
    trend = trend_from_points(table["AT"], table["TEY"], table["TAT"], table["CDP"])
    assert trend.overall_power_pct_per_k == pytest.approx(-0.6, abs=0.02)
    assert trend.exhaust_temperature_k_per_k == pytest.approx(0.5, abs=0.02)
    assert trend.pressure_pct_per_k == pytest.approx(-0.3, abs=0.02)


def test_gate2_base_load_follows_ge_published_ambient_curve(model) -> None:
    from turbineiq.validation.ger3567 import TOLERANCE_PTS, compare

    for row in compare(model):
        for quantity, tolerance in TOLERANCE_PTS.items():
            gap = row[f"{quantity}_model"] - row[f"{quantity}_ge"]
            assert abs(gap) <= tolerance, (row["ambient_c"], quantity, gap)
