from dataclasses import replace

import pytest

from turbineiq.engineering.ge6b03 import (
    GE_6B03_CATALOG,
    GasPathParameters,
    Ge6b03GasPath,
    calibrate_to_catalog,
)

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")


@pytest.fixture(scope="module")
def calibration():
    return calibrate_to_catalog()


def test_gate1_design_point_matches_public_catalog(calibration) -> None:
    # Phase 1 gate: within +/-2 % of the published ISO rating for every target.
    assert calibration.max_abs_relative_error < 0.02
    point = calibration.point
    assert point.net_output_mw == pytest.approx(GE_6B03_CATALOG.net_output_mw, rel=0.02)
    assert point.net_efficiency_lhv == pytest.approx(
        GE_6B03_CATALOG.net_efficiency_lhv, rel=0.02
    )
    assert point.exhaust_temperature_c == pytest.approx(
        GE_6B03_CATALOG.exhaust_temperature_c, rel=0.02
    )
    assert point.exhaust_mass_flow_kg_s == pytest.approx(
        GE_6B03_CATALOG.exhaust_mass_flow_kg_s, rel=0.02
    )
    assert point.compressor_discharge_pressure_bar == pytest.approx(
        GE_6B03_CATALOG.ambient_pressure_bar * GE_6B03_CATALOG.pressure_ratio
    )
    # Heat rate is implied by efficiency; the catalog prints 10,779 kJ/kWh.
    assert point.heat_rate_kj_per_kwh == pytest.approx(10779, rel=0.02)


def test_calibrated_effective_parameters_are_physically_plausible(calibration) -> None:
    params = calibration.parameters
    point = calibration.point
    assert 1000 < params.firing_temperature_c < 1250
    assert 0.84 < params.turbine_isentropic_efficiency < 0.93
    assert 0.93 < params.drivetrain_efficiency < 0.995
    assert 120 < params.air_mass_flow_kg_s < 150
    # Not a calibration target: an independent plausibility check.
    assert 330 < point.compressor_discharge_temperature_c < 400
    assert 2.0 < point.air_to_stoichiometric_ratio < 4.0


def test_shaft_energy_balance_closes(calibration) -> None:
    point = calibration.point
    shaft = point.turbine_power_mw - point.compressor_power_mw
    assert point.net_output_mw == pytest.approx(
        shaft * calibration.parameters.drivetrain_efficiency, rel=1e-6
    )
    assert point.exhaust_mass_flow_kg_s == pytest.approx(
        point.air_mass_flow_kg_s + point.fuel_mass_flow_kg_s, rel=1e-9
    )


def test_hot_ambient_reduces_output(calibration) -> None:
    model = Ge6b03GasPath()
    iso = calibration.parameters
    hot_c = 45.0
    # Fixed inlet volume flow: mass flow scales with ambient density.
    density_ratio = (iso.ambient_temperature_c + 273.15) / (hot_c + 273.15)
    hot = replace(
        iso,
        ambient_temperature_c=hot_c,
        air_mass_flow_kg_s=iso.air_mass_flow_kg_s * density_ratio,
    )
    iso_point = model.solve(iso)
    hot_point = model.solve(hot)
    assert hot_point.net_output_mw < 0.85 * iso_point.net_output_mw
    assert hot_point.net_efficiency_lhv < iso_point.net_efficiency_lhv


def test_assumptions_are_reported(calibration) -> None:
    joined = " ".join(calibration.assumptions)
    assert "humidity" in joined
    assert "Compressor isentropic efficiency fixed" in joined
    payload = calibration.to_dict()
    assert payload["target"]["source"].startswith("GE Vernova 2025")


@pytest.mark.parametrize(
    "field, value",
    [
        ("air_mass_flow_kg_s", 0.0),
        ("pressure_ratio", 1.0),
        ("firing_temperature_c", 10.0),
        ("turbine_isentropic_efficiency", 1.2),
        ("drivetrain_efficiency", 0.0),
    ],
)
def test_invalid_parameters_are_rejected(field: str, value: float) -> None:
    params = GasPathParameters(
        air_mass_flow_kg_s=140.0,
        firing_temperature_c=1100.0,
        compressor_isentropic_efficiency=0.86,
        turbine_isentropic_efficiency=0.88,
    )
    with pytest.raises(ValueError):
        Ge6b03GasPath().solve(replace(params, **{field: value}))
