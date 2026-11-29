# GE 6B.03 off-design model and gate 2 (Phase 2)

Modules: `src/turbineiq/engineering/offdesign.py` (off-design and control) and `src/turbineiq/validation/uci551.py` (gate 2). Tests: `tests/test_ge6b03_offdesign.py`.

## Physics

The calibrated Phase 1 design point is saved as the reference state. Off-design is solved by TESPy against that state:

- **Compressor:** a `TurboCompressor` that follows a characteristic map in corrected speed and non-dimensional flow, with an inlet guide vane (IGV) correction. The shaft turns at constant mechanical speed, so ambient temperature changes the corrected speed.
  - The pressure-ratio map is TESPy's default (Plis et al. 2016).
  - The efficiency map is a **generic smooth bowl** peaking at the design point (`smooth_efficiency_map`). TESPy's default efficiency map placed the design point on a steep flank, so compressor efficiency fell from 0.86 to 0.80 on a cold day and cold-day power flattened to about −0.2 %/K. That contradicts the real data, which is steepest on the cold side. The replacement is an assumption, not a measured 6B.03 map.
- **Turbine:** Stodola cone law plus TESPy's default efficiency characteristic.
- **Combustor:** fixed pressure ratio and heat-loss efficiency, as in Phase 1.

## Control (simplified, generic, not GE or Mark VIe logic)

| Mode | What is held | What moves |
|---|---|---|
| Base load | Firing temperature at its limit (the calibrated effective value), IGVs open | Output follows ambient |
| Part load, stage 1 | Exhaust temperature at the base-load value for that ambient | IGVs close, up to 28° (assumption) |
| Part load, stage 2 | IGVs at 28° | Firing temperature drops, down to 850 °C (modelled turndown) |

`Ge6b03OffDesign.dispatch(demand_mw, ambient_c)` picks the mode. It flags a demand above base load, and rejects a demand below the modelled turndown.

Results at 15 °C, 1.01325 bar:

| Demand | Mode | IGV closure | Firing T | Exhaust T | Efficiency |
|---:|---|---:|---:|---:|---:|
| 45.0 MW | base load | 0° | 1117 °C | 561 °C | 33.4 % |
| 35.0 MW | IGV control | 14.2° | 1074 °C | 561 °C | 31.3 % |
| 30.0 MW | IGV control | 20.9° | 1051 °C | 561 °C | 29.9 % |
| 20.0 MW | firing reduction | 28° | 923 °C | 496 °C | 26.5 % |

Base load against ambient:

| Ambient | Output | Efficiency | Exhaust T | Pressure ratio |
|---:|---:|---:|---:|---:|
| −6 °C | 52.3 MW | 34.8 % | 550 °C | 13.76 |
| 15 °C | 45.0 MW | 33.4 % | 561 °C | 12.80 |
| 33 °C | 38.3 MW | 31.9 % | 576 °C | 11.73 |
| 45 °C | 33.2 MW | 30.5 % | 590 °C | 10.81 |

### Numerical notes

- The compressor map is piecewise linear, so Newton iterations can stall on a kink with negligible residuals. A stalled solve is accepted only if every scaled residual is below 1e-4 (`STALL_TOLERANCE`). This uses TESPy internals, which is one reason TESPy is pinned below 0.13.
- Below about 850 °C firing temperature with the IGVs closed, solves stall with larger residuals. That is why the modelled turndown is 850 °C (about 37 % load at ISO). Real emissions-compliant turndown for this class is typically higher anyway.

## Gate 2: ambient trends against real data

**Status: partial. Run on a partial third-party copy, not yet on the official files.**

The UCI site was blocked from the build environment, so the check ran on a GitHub mirror of `gt_2015.csv`: 3,999 rows without a header, against the 7,384 in the official 2015 file. Re-run it on the official download with `python -m turbineiq.validation.uci551 data/external/uci551`.

Base-load rows (TIT ≥ 1098 °C, n = 1,167) were binned by ambient temperature. Trends are normalized to the 15 °C value:

| Trend | UCI data (mirror subset) | Model | Verdict |
|---|---:|---:|---|
| Exhaust temperature vs ambient | +0.56 K/K | +0.65 K/K | Agrees (≈ 15 %) |
| Output, cold side (≤ 15 °C) | −0.56 %/K | −0.78 %/K | Same sign and order. Model steeper |
| Output, warm side (≥ 15 °C) | −0.25 %/K | −0.82 %/K | **Disagrees** (about 3×) |
| Compressor discharge pressure | −0.29 %/K | −0.41 %/K | Model steeper |

**Interpretation (inference, not verified):** on the warm side the real unit's output and its compressor discharge pressure both flatten together. That is the signature of the compressor *inlet* temperature rising more slowly than ambient, which is what inlet cooling (evaporative coolers or chillers) does. The dataset records ambient temperature, not compressor inlet temperature, and its description does not say whether the unit has inlet conditioning. The model has no inlet cooling and follows the textbook constant-firing-temperature derate.

**Decision:** I did not tune the 6B.03 model to match a different, larger machine with unknown inlet equipment. The gate is recorded as partial. Next steps:

1. Re-run on the official full dataset (2011–2015).
2. If a real 6B.03's data becomes available (with permission), calibrate the map against it instead. That is what Loop B is for.
3. Optionally add an inlet-cooling component (evaporative cooler effectiveness) as an explicit model option, and test whether it explains the warm-side trend.
