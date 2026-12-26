# Real-data check on public turbine data

Module: `src/turbineiq/validation/real_data.py`. Tests: `tests/test_real_data.py`. Results: `docs/validation/real-data/summary.json` and the two charts in `docs/validation/real-data/`.

```
python -m turbineiq.validation.real_data data/external/uci551 --out docs/validation/real-data --tables data/external/twin_tables.npz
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

Without any change, the twin underpredicts output on hot days (by 5.2 % above 30 °C) and overpredicts it on cold days (by 3.3 % below 5 °C). The real unit loses only about half as much output per degree of warm weather as the model does. This is the same divergence that gate 2 found ([GE_6B03_OFFDESIGN.md](../physics/GE_6B03_OFFDESIGN.md)).

The data points to inlet cooling. Above 15 °C, output falls by 0.10 MW for each point of relative humidity; below 15 °C, humidity has no effect (+0.006 MW per point). An evaporative cooler or fogger produces exactly that pattern, because it cools the inlet air more when the air is dry. **This is an inference.** The data set does not describe the inlet system.

The variant feeds the model an estimated compressor inlet temperature, using two more parameters fitted on 2011 only. The fit chose a cooler that switches on above 17 °C with an effectiveness of 1.0, which is at the top of the allowed range. That value is high for a media cooler and plausible for fogging, and it may also absorb part of the model's own slope error. With the variant, the output error falls to 1.3 %, and the bias across ambient bins stays within ±0.7 % from 5 °C to 40 °C (−1.9 % below 5 °C).

### Part load (unseen years, 22,455 rows)

With its generic control logic, the twin predicts part-load CDP 3.0 % too high on average (mean error 3.1 %). A regression that also uses the measured output gets 0.56 %. The error is a steady bias, not noise.

The reason is the control logic. The real unit holds its exhaust at about 550 °C while the IGVs close at part load (median 549.97 °C, against 536.7 °C at base load). The generic logic holds the base-load exhaust temperature instead. A hotter exhaust at the same output needs less air, so the real unit's CDP falls further.

The twin now accepts that setting (`ControlLimits.part_load_exhaust_c`, set from a site profile). With the isotherm read from 2011 part-load data (550 °C, or 579.2 °C in model terms after the exhaust offset), the part-load CDP error falls from **3.1 % to 1.3 %**, with a remaining bias of −1.2 %. The rest is likely the IGV flow characteristic of this larger machine, which cannot be fitted without IGV angle data.

### Filter changes found without a maintenance log

The base-load filter pressure drop rises slowly and then falls in clear steps. The check finds **five changes**, at about 2,100, 10,100, 14,100, 20,900 and 28,600 running hours. They occur when the pressure drop reaches 5.4 to 6.3 mbar and bring it back to 3.7 to 4.8 mbar. Between changes, it rises 0.07 to 0.48 mbar per 1,000 running hours.

This is the first real reference for the simulator's filter assumptions. Those assumptions are far more aggressive: a 5 mbar clean filter, 3 mbar per 1,000 h at first and rising, a 35 mbar trip, and an advisor limit of 30 mbar. The simulator was set up for desert dust, so it is not contradicted by one temperate site, but the gap is a factor of about 10. The advisor's 30 mbar limit would never act on a unit like this one. A per-site limit should be set from the site's own filter history.

### Summer test: one winter of history, predict summer

This is the realistic case for a new unit. Every model sees only 2011 base-load hours at or below 12 °C (680 rows, 3 to 12 °C). All of them then predict the hot hours (≥ 25 °C) of 2012 to 2015 (1,902 rows).

| Predicted at ≥ 25 °C | Twin | Twin, told the inlet cooler | Regression on cold 2011 |
|---|---:|---:|---:|
| Output, mean error | 4.9 % | **1.5 %** | 2.5 % |
| Compressor discharge pressure | 1.2 % | 1.3 % | 0.9 % |
| Exhaust temperature | 5.9 K | 8.8 K | 4.4 K |

"Told the inlet cooler" means the cooler is taken from site documentation, not fitted: a typical media cooler with 0.85 effectiveness, running above 15 °C. A cooler cannot be fitted from cold data, because it is off then.

The result is mixed. Given what the site would know about its inlet system, the physics extrapolates output better than the data model (1.5 % against 2.5 %). Without that knowledge it does worse (4.9 %). For exhaust temperature and CDP, the plain linear trend extrapolates better than the twin. The twin's exhaust temperature against compressor inlet temperature is the weak spot to improve.

### Exhaust temperature shift in 2014

At about 23,500 running hours (during 2014), measured exhaust temperature rises by about 5 K relative to the twin and stays up to the end of 2015. Output and CDP do not change in the same way. Possible causes are turbine-section wear, a thermocouple or control change, or an exhaust-temperature retune. Without a log the cause cannot be named. This is the kind of event the twin is meant to raise for an engineer to explain.

## Site profile

The three findings above are now settings of a **site profile** (`src/turbineiq/twin/site.py`), one small JSON file per unit. The fitted profile for this unit is in `docs/validation/real-data/uci551-site.json`:

| Setting | UCI 551 unit | Generic default |
|---|---:|---:|
| Clean filter pressure drop | 4.02 mbar | 5 mbar |
| Filter change limit (advisor) | 5.57 mbar | 30 mbar |
| Filter loading | 0.21 mbar per 1,000 h | 3 mbar per 1,000 h, then faster |
| Inlet cooler | effectiveness 1.0 above 17 °C (fitted) | none |
| Part-load exhaust isotherm (model terms) | 579.2 °C | base-load value |

- `SiteProfile.from_filter_history` fits the filter settings from any site's pressure-drop history. The clean value is the median level after a change, the limit is the median level at which the site has changed filters, and the loading rate is the median rise between changes.
- `advisor_config()` gives the advisor the site's filter limit, and prices losses at the measured compressor inlet temperature when there is a cooler.
- `degradation_rates()` gives the plant simulator the site's filter loading, linear as in the real history.
- `control_limits()` sets the part-load isotherm.
- `python -m turbineiq.twin.replay … --site site.json` uses the profile when replaying recorded data.
- The default profile changes nothing.

## Maintenance advice with the real filter (simulated plant)

*Development results: one-year runs whose calendars wash on day 360, which favours the twin, and an advisor without the
later overdue rule. The final comparison is the [research test run](research/RESULTS.md), where the twin roughly tied a
tuned calendar.*

Gate 5 compares the twin's maintenance advice with fixed calendars (an offline wash every 30 or 60 days) on the simulated 6B.03 over one year, in three operating patterns, with 8 random plants per pattern. Here the simulated plant uses this unit's real filter behaviour from the site profile (`docs/validation/gate5-site/site.json`).

The first try (7 Dec) lost everywhere: the advisor checked the filter limit on single noisy readings, and with a real filter band of only 1.55 mbar it changed filters far too often. The advisor now checks the limit on a 7-day average of readings (`AdvisorConfig.filter_dp_smoothing_h`, 168 h for real-data site profiles, 0 by default so older behaviour is unchanged).

Results with that fix (8 seeds, `docs/validation/gate5-site/results-filter-smoothing/`). The gain is the twin's net margin minus the calendar's, per year, on the same simulated plant:

| Pattern | vs 30-day calendar: mean (90 % CI) | won | vs 60-day calendar: mean (90 % CI) | won |
|---|---:|---:|---:|---:|
| Constant load | +$24.0k (+14.9k to +33.1k) | 8/8 | +$33.1k (+14.3k to +52.0k) | 7/8 |
| Dust season | +$23.9k (+11.6k to +36.2k) | 7/8 | +$33.9k (+3.3k to +64.5k) | 5/8 |
| Daily cycling | +$43.7k (+29.1k to +58.3k) | 8/8 | +$5.6k (−0.9k to +12.1k) | 5/8 |

- The twin washed 5 to 8 times a year, against 12 and 6 for the calendars. Filter changes were the same as the calendars' (about 1 a year) and there were no filter trips.
- The gains are 0.1 to 0.7 % of a net margin of about $5–6M a year.
- Against the 60-day calendar under daily cycling the gain is not distinguishable from zero.
- **These are simulator results.** Only the filter settings come from real data. Fouling, wash recovery, prices and costs are the simulator's assumptions, so the dollar figures are not a forecast of savings at a real plant.

### Stress test: where the advice stops paying

The same comparison was rerun with one simulator assumption moved at a time, on the same 8 plants per pattern (`python -m turbineiq.validation.gate5 --stress NAME`, full table in `docs/validation/gate5-site/stress/TABLE.md`). Scenarios: fouling half as fast and deep, or twice as fast and 1.5 times as deep; washes that leave 30–50 % of the fouling; power at 40 or 80 USD/MWh; gas at 8 USD/GJ with power at 110 USD/MWh; a wash costing 30k USD.

- In 41 of the 42 stressed comparisons the twin's mean gain was positive. It adapts its wash count to the case: about 3 a year with slow fouling, 4 with a dear wash, 11 with fast fouling.
- **The one loss:** daily cycling with export-price gas and 110 USD/MWh power, against the 30-day calendar: −16.6k USD a year (90 % CI −26.9k to −6.2k), won 2 of 8. When fouling is expensive and the unit cycles daily, washing monthly beats the twin.
- **Not distinguishable from zero** (90 % CI crosses zero) in 7 more: daily cycling with fast fouling (both calendars), dust season with poor washes (both), daily cycling vs 60 days with poor washes or dear power, and dust season vs 60 days with a dear wash.
- Before the fix below, the weak spot was daily cycling when fouling costs a lot. The cause was wash timing, not the loss estimate.

### Daily cycling: washing in the low-load hours

The calendars wash every 30 or 60 days at midnight, which on a daily-cycling unit falls in the 20:00–08:00 part-load period, so the 8 h offline forgo only part-load margin. The twin washed whenever its cost rule was met, often by day at base load. On this model the difference is about 2.8k USD a wash at base prices and 4.6k at export prices.

The advisor now holds a wash that falls due at base load until the next part-load period, if the unit ran at part load in the last 24 h and the downtime saved outweighs half a day of fouling loss (`AdvisorConfig.wash_low_load_window_h`, 24 h; 0 turns it off). Base-load units are unchanged, so only daily cycling was rerun (`docs/validation/gate5-site/low-load-wash/TABLE.md`):

| Daily cycling | vs 30-day before → now | vs 60-day before → now |
|---|---|---|
| Base case | +43.7k → +49.9k, 8/8 | +5.6k → +11.8k (CI +5.6k to +18.0k), 7/8 |
| Fast fouling | +7.6k → +17.9k, 8/8 | +15.8k → +26.1k, 8/8 |
| Poor washes | +46.6k → +52.6k, 8/8 | +5.6k → +11.6k, 6/8 |
| Cheap power | +51.5k → +57.4k, 8/8 | +6.8k → +12.7k, 8/8 |
| Dear power | +23.8k → +43.8k, 7/8 | +5.5k → +25.5k, 8/8 |
| Export gas | **−16.6k → +7.6k** (CI −0.2k to +15.4k), 6/8 | +19.1k → +43.2k, 8/8 |
| Slow fouling, dear wash | unchanged (+117k, +172k) | unchanged (+32k, +44k) |

USD per year, mean of 8 seeds. Every daily-cycling case now has a positive mean gain against both calendars, and all but one have a 90 % interval above zero; the exception (export gas vs 30 days) is marginal. The dear-power figures were taken from the run's log because its results file could not be committed (see `low-load-wash/dear_power/SOURCE.txt`).

## What this does and does not show

**It shows:** the twin's physics, calibrated with three numbers on one year, predicts a different and larger machine's base-load output within about 2.4 % on four later years, or 1.3 % once inlet cooling is included. That is as good as a regression fitted directly to the data. Residuals against the twin pick out real events (filter changes, the 2014 exhaust shift) without any maintenance records.

**It does not show:**

- **That the health estimator works on real data.** The UKF needs compressor discharge temperature and fuel flow, and UCI 551 has neither. The estimator has still only been tested against the simulator.
- **That the maintenance advice is right at a real plant.** There are no costs, washes or work orders in the data; the gate 5 results above are on the simulator.
- **That the twin beats a data-only model at prediction.** Within the conditions it was calibrated in, it ties. When extrapolating from winter to summer, it wins on output only if the inlet system is known, and loses on exhaust temperature and CDP.
- **Anything about a 6B.03 specifically.** The unit is about 3.5 times larger, and its exact model is not published.

## Data sets considered and not used

- **UCI 294, combined-cycle power plant.** It gives whole-plant output (gas and steam turbines together) with a steam-side vacuum, and its rows were shuffled by the publishers, so there is no time order. It cannot test a simple-cycle gas turbine model or any degradation.
- **NASA C-MAPSS.** This is simulated turbofan data from NASA's engine model, not field measurements. It is built for remaining-useful-life prediction, which TurbineIQ does not have yet. It would test a new component rather than the twin, so it is left for when a remaining-life feature is planned.

## What real plant data would add

An export from one 6B-class or similar unit with compressor discharge temperature, fuel flow, IGV angle, timestamps and a list of washes and filter changes would allow:

- the first test of the health estimator on a real machine;
- checking that detected recoveries line up with logged washes;
- fitting the site's real filter and fouling rates, and its part-load control curve.
