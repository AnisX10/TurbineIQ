"""Natural gas (as methane) with hydrogen in the turbine model, at base load. A calculation, not a test.

The compressor, turbine and firing temperature stay those of the methane calibration. No flame,
NOx, blade cooling or fuel system is modelled. Run from the repository root:
    python -W ignore docs/validation/research/hydrogen/hydrogen_blend.py
"""

from turbineiq.engineering.offdesign import NEW_AND_CLEAN, Ge6b03OffDesign, HealthState

M_H2, M_CH4, M_CO2 = 2.01588, 16.0425, 44.0095  # g/mol
KWH_PER_KG_H2 = 51.2  # electrolyser system, IRENA 2020 (65 % on the lower heating value)
FOULED = HealthState(-0.035, -0.025, 0.0)  # an example: -3.5 % air flow, -2.5 % compressor efficiency


def main() -> None:
    model = Ge6b03OffDesign()
    fuel = model._gas_path.c_fuel
    print("H2 vol% | air C | compressor | MW | efficiency % | CO2 kg/MWh | exhaust C | H2 kg/h | electrolyser MW")
    for temperature in (15.0, 45.0):
        for share in (0.0, 0.05, 0.10, 0.20, 0.30):
            hydrogen = share * M_H2 / (share * M_H2 + (1 - share) * M_CH4)  # mass fraction
            fuel.set_attr(fluid={"CH4": 1 - hydrogen, "CO2": 0.0, "H2": hydrogen})
            for name, health in (("clean", NEW_AND_CLEAN), ("fouled", FOULED)):
                model.apply_health(health)
                p = model.base_load(temperature).point
                kg_h = p.fuel_mass_flow_kg_s * 3600
                co2 = kg_h * (1 - hydrogen) * M_CO2 / M_CH4 / p.net_output_mw
                print(
                    f"{share * 100:.0f} | {temperature:.0f} | {name} | {p.net_output_mw:.2f} |"
                    f" {p.net_efficiency_lhv * 100:.2f} | {co2:.1f} | {p.exhaust_temperature_c:.1f} |"
                    f" {kg_h * hydrogen:.0f} | {kg_h * hydrogen * KWH_PER_KG_H2 / 1000:.1f}"
                )


if __name__ == "__main__":
    main()
