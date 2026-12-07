# GE 6B.03 design-point calibration (Phase 1, gate 1)

Module: `src/turbineiq/engineering/ge6b03.py`. Test: `tests/test_ge6b03_model.py`.

## Why a new model

Before Phase 1, the constant-property model in `engineering/core.py` gave **25.5 MW, 37.5 % efficiency and 495 °C exhaust** at its defaults. With the 6B.03 pressure ratio (12.8) and 142 kg/s of air it gave **36.0 MW, 38.1 %, 485 °C**. The catalog rating is **45 MW, 33.4 %, 561 °C**. Constant specific heats, no combustion chemistry and no account of real losses make efficiency too high and power and exhaust temperature too low. `core.py` stays in place for the existing synthetic replay until later phases switch over.

## Model

A [TESPy](https://github.com/oemof/tespy) network (MIT licence): compressor → diabatic combustion chamber (methane, stoichiometric chemistry) → turbine → stack, with a shaft and a lumped drivetrain to the grid. Gas properties are real-gas mixtures via CoolProp.

## Target (public)

GE Vernova 2025 Gas Power catalog (GEA35241), 6B.03, ISO conditions, natural gas, net plant rating:

| Quantity | Catalog |
|---|---:|
| Net output | 45.0 MW |
| Net efficiency (LHV) | 33.4 % |
| Heat rate (LHV) | 10,779 kJ/kWh |
| Pressure ratio | 12.8 |
| Exhaust temperature | 561 °C |
| Exhaust mass flow | 145.1 kg/s |

## What the calibration found

**1. The catalog values are tied together by the first law.** Once net output, efficiency (so fuel input) and exhaust mass flow are fixed, the energy balance fixes the exhaust enthalpy. The catalog's 561 °C exhaust only closes if about **4.3 % of shaft power** is lost somewhere the gas-path model does not represent: gearbox (the 6B.03 is geared), generator, auxiliaries, humidity and other unmodelled effects. These are lumped into one calibrated **drivetrain efficiency (≈ 0.957)**. A fixed 0.985 generator efficiency left a 0.3 to 0.4 % residual on every target that no choice of component efficiencies could remove.

**2. Compressor efficiency cannot be separated using catalog data alone.** Compressor efficiency, firing temperature and turbine efficiency form a one-parameter family that fits the catalog equally well. Compressor efficiency is therefore a **stated assumption (0.86)** until a compressor discharge temperature (CTD) measurement is available. This is exactly the kind of gap the Phase 2 estimator and real data will close.

## Result (eta_c = 0.86 assumed)

| Fitted effective parameter | Value |
|---|---:|
| Air mass flow | 142.4 kg/s |
| Firing temperature (effective rotor inlet) | ≈ 1117 °C |
| Turbine isentropic efficiency | ≈ 0.882 |
| Drivetrain efficiency (lumped) | ≈ 0.957 |

All four targets are matched to better than 1e-6 relative error, comfortably inside the ±2 % gate. Values that were *not* calibrated, used as checks: compressor discharge ≈ 366 °C at 12.97 bar, and air-to-stoichiometric ratio ≈ 3.1. Both are in the expected range for this class of machine.

The fitted firing temperature is an *effective* value. It absorbs cooling-air mixing and other effects the model does not represent. It is not the OEM firing temperature and must not be used as a limit.

## Assumptions

- Dry air, ISO ambient (15 °C, 1.01325 bar). Humidity is not modelled.
- Fuel is pure methane at 25 °C. Real natural-gas composition is not modelled.
- Combustor pressure ratio 0.97, heat-loss efficiency 0.99.
- No explicit cooling-air, leakage, inlet or exhaust pressure losses.
- Design-mode solution only. Off-design behaviour (compressor map, choked turbine, IGV and exhaust-temperature control) is Phase 2.

## Next

Phase 2 adds off-design physics: a scaled generic compressor map, turbine flow capacity, an IGV schedule and exhaust-temperature control. It will then check the ambient-temperature trend against the real UCI gas turbine dataset (gate 2).
