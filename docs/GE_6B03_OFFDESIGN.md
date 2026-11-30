# GE 6B.03 off-design model and gate 2 (Phase 2)

Modules: `src/turbineiq/engineering/offdesign.py` (off-design and control) and `src/turbineiq/validation/uci551.py` (gate 2). Tests: `tests/test_ge6b03_offdesign.py`.

## Physics

The calibrated Phase 1 design point is saved as the reference state. Off-design is solved by TESPy against that state:

- **Compressor:** a `TurboCompressor` that follows a characteristic map in corrected speed and non-dimensional flow, with an inlet guide vane (IGV) correction. The shaft turns at constant mechanical speed, so ambient temperature changes the corrected speed.
  - **Pressure-ratio map:** the TESPy default (Plis et al. 2016), with flow deviations from design scaled by `speed_flow_sensitivity = 0.55`. Unscaled, corrected flow reacted about 1.7× too strongly to corrected speed: base-load exhaust flow fell 15.6 % from 15 °C to 45 °C, against about 11 % on GE's published curve. The factor was fitted to GE's exhaust-flow line (below).
  - **Efficiency map:** a **generic smooth bowl** peaking at the design point (`smooth_efficiency_map`). TESPy's default efficiency map placed the design point on a steep flank, so compressor efficiency fell from 0.86 to 0.80 on a cold day and cold-day power flattened to about −0.2 %/K. That contradicts both references. The replacement is an assumption, not a measured 6B.03 map.
- **Turbine:** Stodola cone law plus TESPy's default efficiency characteristic.
- **Combustor:** fixed pressure ratio and heat-loss efficiency, as in Phase 1.

## Control (simplified, generic, not GE or Mark VIe logic)

| Mode | What is held | What moves |
|---|---|---|
| Base load | Firing temperature at its limit (the calibrated effective value), IGVs open | Output follows ambient |
| Part load, stage 1 | Exhaust temperature at the base-load value for that ambient | IGVs close, up to 28° (assumption) |
| Part load, stage 2 | IGVs at 28° | Firing temperature drops (marched down in 25 K steps, then refined) |

`Ge6b03OffDesign.dispatch(demand_mw, ambient_c)` picks the mode. It flags a demand above base load, and rejects a demand below the modelled turndown.

Results at 15 °C, 1.01325 bar:

| Demand | Mode | IGV closure | Firing T | Exhaust T | Efficiency |
|---:|---|---:|---:|---:|---:|
| 45.0 MW | base load | 0° | 1117 °C | 561 °C | 33.4 % |
| 35.0 MW | IGV control | 14.2° | 1074 °C | 561 °C | 31.3 % |
| 30.0 MW | IGV control | 20.9° | 1051 °C | 561 °C | 29.9 % |
| 20.0 MW | firing reduction | 28° | 924 °C | 496 °C | 26.5 % |

Base load against ambient:

| Ambient | Output | Efficiency | Exhaust T | Pressure ratio | Air flow |
|---:|---:|---:|---:|---:|---:|
| −6 °C | 51.5 MW | 34.7 % | 552 °C | 13.56 | 150.7 kg/s |
| 15 °C | 45.0 MW | 33.4 % | 561 °C | 12.80 | 142.4 kg/s |
| 33 °C | 39.3 MW | 32.1 % | 572 °C | 12.00 | 133.6 kg/s |
| 45 °C | 35.2 MW | 31.0 % | 581 °C | 11.33 | 126.1 kg/s |

### Numerical notes

- The compressor map is piecewise linear, so Newton iterations can stall on a kink with negligible residuals. A stalled solve is accepted only if every scaled residual is below 1e-4 (`STALL_TOLERANCE`). This uses TESPy internals, which is one reason TESPy is pinned below 0.13.
- With the IGVs closed, solves stall with larger residuals below about 870 °C firing temperature at 15 °C. The modelled turndown is therefore about 18 MW (≈ 40 % load) at ISO, and `dispatch` says so when a demand is lower. Real emissions-compliant turndown for this class is typically in that region or higher anyway.

## Gate 2: ambient trends

**Status: passed against GE's published curve. The UCI comparison is documented as a known divergence.**

### Reference 1: GE GER-3567H, Figure 9 (pass)

GE's "Gas Turbine Performance Characteristics" (GER-3567H, 10/00), Figure 9, plots output, exhaust flow and heat rate against *compressor inlet* temperature for a single-shaft MS7001. These are the same quantities and the same independent variable as the model, with no inlet-cooling ambiguity. GE says each model has its own curve, so this is a class-level reference, not 6B.03 data. The end points were read from the plot (±1 point) and are stored in `validation/ger3567.py`. Tolerances are ±3.5 points for output and exhaust flow, and ±3.0 for heat rate.

| Compressor inlet | Output model / GE | Exhaust flow model / GE | Heat rate model / GE |
|---:|---:|---:|---:|
| −10 °C | 117.5 / 114.7 | 107.1 / 110.4 | 95.6 / 97.4 |
| 0 °C | 110.2 / 108.6 | 104.2 / 106.4 | 97.3 / 98.8 |
| 30 °C | 89.3 / 90.1 | 94.8 / 94.5 | 103.4 / 103.1 |
| 45 °C | 78.1 / 80.9 | 88.5 / 88.5 | 107.7 / 105.2 |

All points are within tolerance (`test_gate2_base_load_follows_ge_published_ambient_curve`). What remains is that the model is about 0.1 %/K steeper in output and heat rate than the MS7001 line.

### Reference 2: UCI 551 operating data (known divergence)

Run on the **official** dataset (all five files, 36,733 rows, 9,029 base-load rows with TIT ≥ 1098 °C) using `python -m turbineiq.validation.uci551 data/external/uci551`:

| Trend | UCI data | Model | Verdict |
|---|---:|---:|---|
| Exhaust temperature vs ambient | +0.58 K/K | +0.49 K/K | Agrees (≈ 15 %) |
| Compressor discharge pressure | −0.30 %/K | −0.31 %/K | Agrees |
| Output, cold side (≤ 15 °C) | −0.52 %/K | −0.70 %/K | Model steeper |
| Output, warm side (≥ 15 °C) | −0.35 %/K | −0.70 %/K | **Disagrees** (2×) |

The per-year warm-side slope is consistent (−0.30 to −0.41 %/K for 2011 to 2015), so this is not noise. The UCI unit loses output on hot days at roughly half the rate of both the model and GE's own MS7001 curve, while its discharge pressure trend matches the model. A likely explanation is inlet cooling or another site-specific feature on that unit, since the dataset logs ambient temperature, not compressor inlet temperature. That is an inference I could not verify. Because the model agrees with GE's published curve, which is plotted against compressor inlet temperature, I treat the UCI warm-side gap as a property of that site, not a model error. The model was not tuned to it.

### Data handling

The UCI files are CC BY 4.0. They are not committed: put them in `data/external/uci551/` (gitignored). The GE PDF is not committed either. Only the figure end points, with their citation, are in the code.
