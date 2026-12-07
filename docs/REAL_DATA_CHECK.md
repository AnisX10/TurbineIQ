# Real-data check on public turbine data

Module: `src/turbineiq/validation/real_data.py`. Tests: `tests/test_real_data.py`. Results: `docs/real-data/summary.json` and the two charts in `docs/real-data/`.

```
python -m turbineiq.validation.real_data data/external/uci551 --out docs/real-data --tables data/external/twin_tables.npz
```

The first run solves the off-design model on grids (about a minute) and caches them in the `--tables` file.

## Data

**UCI 551, "Gas Turbine CO and NOx Emission Data Set"** (CC BY 4.0). It holds 36,733 hourly averages from one gas turbine in Turkey, 2011 to 2015. The official zip was downloaded on 7 Dec 2026 (SHA-256 `55fdb1ac…1295`). The rows are in time order within each yearly file (the hour-to-hour autocorrelation of ambient temperature is 0.99), but there are no timestamps, so the row number is used as running hours. There is no maintenance log.

The unit is not a 6B.03. Calibration puts its base-load output at about 3.5 times the 6B.03 rating, roughly 158 MW at 15 °C. Only scale factors carry over, not absolute values.

## Method

The test mirrors how the twin would be commissioned on a new unit:

1. **Calibrate on one year.** On 2011 base-load hours (2,162 rows), fit one scale factor for output, one for compressor discharge pressure (CDP) and one offset for exhaust temperature. Nothing else in the physics model is changed.
2. **Predict four unseen years.** For 2012 to 2015 (6,867 base-load rows), predict output, CDP and exhaust temperature from ambient temperature, pressure and humidity alone.
3. **Compare with two benchmarks fitted to the same 2011 data:** a linear regression on ambient temperature, pressure and humidity (a data-only model), and the 2011 mean (a naive guess).

Base load means the firing temperature is at its limit (TIT ≥ 1098 °C in this data set, 9,029 rows). The other 27,704 rows are part load.

## Results

### Base load, 2012 to 2015 (unseen)

| What is predicted | Twin | Twin + inlet cooling | Data-only regression | Naive (2011 mean) |
|---|---:|---:|---:|---:|
| Output, mean error | 2.4 % | **1.3 %** | 1.3 % | 4.0 % |
| Output, 95 % of hours within | 5.9 % | 3.8 % | | |
| Compressor discharge pressure, mean error | 1.2 % | 1.2 % | 1.1 % | 2.8 % |
| Exhaust temperature, mean error | 4.7 K | 5.3 K | 4.3 K | 7.0 K |

Per year, the twin's output error is 2.4 %, 2.1 %, 2.1 % and 2.9 % for 2012 to 2015. The accuracy does not decay much over four years, so a calibration made once stays useful.

### Why output is off on hot days, and the inlet-cooling variant

Without any change, the twin underpredicts output on hot days (by 5.2 % above 30 °C) and overpredicts it on cold days (by 3.3 % below 5 °C). The real unit loses only about half as much output per degree of warm weather as the model does. This is the same divergence that gate 2 found ([GE_6B03_OFFDESIGN.md](GE_6B03_OFFDESIGN.md)).

The data points to inlet cooling. Above 15 °C, output falls by 0.10 MW for each point of relative humidity; below 15 °C, humidity has no effect (+0.006 MW per point). An evaporative cooler or fogger produces exactly that pattern, because it cools the inlet air more when the air is dry. **This is an inference.** The data set does not describe the inlet system.

The variant feeds the model an estimated compressor inlet temperature, using two more parameters fitted on 2011 only. The fit chose a cooler that switches on above 17 °C with an effectiveness of 1.0, which is at the top of the allowed range. That value is high for a media cooler and plausible for fogging, and it may also absorb part of the model's own slope error. With the variant, the output error falls to 1.3 %, and the bias across ambient bins stays within ±0.7 % from 5 °C to 40 °C (−1.9 % below 5 °C).

### Part load (unseen years, 22,455 rows)

At part load the twin predicts CDP 3.0 % too low on average, against 0.56 % for a regression that also uses the measured output. The error is a steady bias, not noise. The reason is the control logic: the real unit holds its exhaust at about 550 °C at part load (median 549.97 °C, against 536.7 °C at base load). The twin's generic schedule instead closes the IGVs while holding the base-load exhaust temperature. The fix is to load the site's actual exhaust-temperature control curve. Until then, the twin's part-load predictions should not be trusted on a new site.

### Filter changes found without a maintenance log

The base-load filter pressure drop rises slowly and then falls in clear steps. The check finds **five changes**, at about 2,100, 10,100, 14,100, 20,900 and 28,600 running hours. They occur when the pressure drop reaches 5.4 to 6.3 mbar and bring it back to 3.7 to 4.8 mbar. Between changes, it rises 0.07 to 0.48 mbar per 1,000 running hours.

This is the first real reference for the simulator's filter assumptions. Those assumptions are far more aggressive: a 5 mbar clean filter, 3 mbar per 1,000 h at first and rising, a 35 mbar trip, and an advisor limit of 30 mbar. The simulator was set up for desert dust, so it is not contradicted by one temperate site, but the gap is a factor of about 10. The advisor's 30 mbar limit would never act on a unit like this one. A per-site limit should be set from the site's own filter history.

### Exhaust temperature shift in 2014

At about 23,500 running hours (during 2014), measured exhaust temperature rises by about 5 K relative to the twin and stays up to the end of 2015. Output and CDP do not change in the same way. Possible causes are turbine-section wear, a thermocouple or control change, or an exhaust-temperature retune. Without a log the cause cannot be named. This is the kind of event the twin is meant to raise for an engineer to explain.

## What this does and does not show

**It shows:** the twin's physics, calibrated with three numbers on one year, predicts a different and larger machine's base-load output within about 2.4 % on four later years, or 1.3 % once inlet cooling is included. That is as good as a regression fitted directly to the data. Residuals against the twin pick out real events (filter changes, the 2014 exhaust shift) without any maintenance records.

**It does not show:**

- **That the health estimator works on real data.** The UKF needs compressor discharge temperature and fuel flow, and UCI 551 has neither. The estimator has still only been tested against the simulator.
- **That the maintenance advice is right.** There are no costs, washes or work orders in the data.
- **That the twin beats a data-only model at prediction.** Here it ties. Physics matters most outside the conditions a regression was trained on, and after degradation, which this test does not isolate.
- **Anything about a 6B.03 specifically.** The unit is about 3.5 times larger, and its exact model is not published.

## Data sets considered and not used

- **UCI 294, combined-cycle power plant.** It gives whole-plant output (gas and steam turbines together) with a steam-side vacuum, and its rows were shuffled by the publishers, so there is no time order. It cannot test a simple-cycle gas turbine model or any degradation.
- **NASA C-MAPSS.** This is simulated turbofan data from NASA's engine model, not field measurements. It is built for remaining-useful-life prediction, which TurbineIQ does not have yet. It would test a new component rather than the twin, so it is left for when a remaining-life feature is planned.

## What real plant data would add

An export from one 6B-class or similar unit with compressor discharge temperature, fuel flow, IGV angle, timestamps and a list of washes and filter changes would allow:

- the first test of the health estimator on a real machine;
- checking that detected recoveries line up with logged washes;
- fitting the site's real filter and fouling rates, and its part-load control curve.
