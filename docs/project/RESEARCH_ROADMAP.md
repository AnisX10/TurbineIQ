# Research roadmap

What the thesis sets out to show, how each claim will be tested, and which phases produce the evidence. The
[worksite roadmap](ROADMAP.md) and the [real-twin roadmap](REAL_TWIN_ROADMAP.md) say what gets built; this page
says what the building is for. Anything that does not move one of the questions below forward is demo polish and
comes last.

Thesis: mechanical engineering, digital twin and AI, due 2027.

## The claim in one sentence

A physics twin calibrated to public data can estimate compressor fouling from standard gas-path sensors well enough
to time offline washes, and that condition-based timing earns more net margin than a fixed calendar, also when the
grid and the maintenance crew limit when a wash can happen.

## Research questions

### RQ1. Can the twin see fouling it does not measure?

Can a calibrated TESPy model with an unscented Kalman filter estimate compressor flow and efficiency loss from
standard gas-path sensors accurately enough to drive maintenance, and tell sensor drift apart from fouling?

| | |
|---|---|
| **Metric** | Health estimate error (max and RMS, percentage points) against the simulator's hidden truth; time to flag sensor drift; prediction error on real data |
| **Baseline** | Gate 4 bands fixed before the run (0.3 / 0.3 / 0.2 pts); on real data, a linear regression and the naive mean fitted to the same year |
| **Evidence on main** | Gate 4 passes all three gated scenarios, including a plant/model mismatch, and flags a 0.05 K/h exhaust drift at 3.6 K ([HEALTH_ESTIMATOR.md](../physics/HEALTH_ESTIMATOR.md)). On four unseen years of UCI 551, output error 2.4 % (1.3 % with inlet cooling), CDP 1.2 % ([REAL_DATA_CHECK.md](../validation/REAL_DATA_CHECK.md)) |
| **Remaining** | Gate 4 covers one mismatch shape and two simulated weeks. Add a longer run with a non-linear mismatch, and state plainly that real data gives no fouling ground truth: on UCI 551 the twin is checked on what it predicts, not on what it estimates |

RQ1 is mostly answered. It is the foundation for RQ2, not the main result.

### RQ2. Does condition-based washing beat calendar washing, and by how much? (main result)

Over a simulated year, does the twin's wash and filter advice earn more net margin than calendar maintenance, and is
the difference larger than the spread between plants?

| | |
|---|---|
| **Metric** | Net margin per year (true output and fuel from the simulator, minus action costs and margin lost offline), paired per plant; mean gain with a 95 % interval, share of plants won; washes, offline hours and trips as secondary measures |
| **Baselines** | (a) 30-day calendar, the reference fixed before gate 5; (b) the best fixed interval, tuned on separate tuning seeds, which is the fair calendar a careful operator could pick; (c) a hindsight calendar (best interval per plant, chosen after the fact), which shows how good any fixed calendar could be on that plant; the twin can beat it, so it is a reference, not an upper bound |
| **Evidence on main** | Gate 5 (4 seeds, generic filter): the twin beat the 30-day calendar in all three load patterns, but only the daily-cycle gain had a 95 % interval above zero. With the real UCI 551 filter (8 seeds): +24k to +50k USD a year against 30 days, 90 % intervals above zero; against 60 days, positive after the low-load wash hold but small. A stress test moves one assumption at a time ([MAINTENANCE_ADVISOR.md](../physics/MAINTENANCE_ADVISOR.md), [REAL_DATA_CHECK.md](../validation/REAL_DATA_CHECK.md)) |
| **Remaining** | A final run on **fresh seeds** with the protocol below (test seeds 2001 to 2030). The 8 seeds on main were used while fixing the advisor (filter smoothing after the 7 Dec loss, then the low-load hold), so they are now development seeds and should not carry the final claim |

### RQ3. Does the advantage survive grid and crew constraints?

When washes can only happen when the grid allows the unit off and a crew is available, does condition-based timing
still beat a calendar that faces the same constraints, and what do the constraints cost?

| | |
|---|---|
| **Metric** | Same as RQ2, plus the cost of each constraint (gain unconstrained minus gain constrained), washes deferred or refused, and how long recommendations waited |
| **Baseline** | The same calendars under the same constraints: a calendar wash that falls on a blocked day moves to the next allowed slot |
| **Evidence on main** | None yet. The low-load wash hold (daily cycling) is a first, single-constraint version: holding a due wash for the next part-load period raised the gain against both calendars |
| **Remaining** | Phase 8a (grid events, PR 30), a thin Phase 9a (crew availability), and Phase 10 (planner and comparison) |

## Evaluation protocol for RQ2 and RQ3

Fixed on 2026-12-14, before any tuning or test run. Anything below that changes after a test result has been seen is
reported as a change, with the reason and both results.

### 1. Seeds: three disjoint sets

| Set | Seeds | Used for |
|---|---|---|
| Development | 7, 51, 101 to 108 | Everything on main so far (gate 5, site runs, stress, the advisor fixes). Never used again for a claim |
| Tuning | 1001 to 1010 | Choosing the calendar interval and the planner settings (below). Results reported in an appendix only |
| Test | 2001 to 2030 | The final comparison. Run once, with the settings frozen |

A seed fixes one plant (fouling speed and depth, wash recovery, filter loading, dust season), its sensor noise, its
crew absences and its grid calendar, so every policy faces the same plant and the comparison is paired.

### 2. What is fixed before the test run

* **Plant and economics.** The UCI 551 site profile (`docs/validation/gate5-site/site.json`), placeholder prices as on
  main, 365 days, 4 h steps, load patterns `constant`, `dust_season` and `daily_cycle`.
* **Advisor.** The settings on main at the frozen commit, with no change after tuning except the two planner
  settings below.
* **Constraint sets.** C0: none. C1: `day_crew` (one crew, Monday to Friday 07:00 to 19:00, away one working day in
  ten). C2: `day_crew` plus the synthetic grid calendar (planned line outages known ahead, days when the grid
  operator refuses an outage, short unplanned line trips; see [GRID_MODEL.md](../physics/GRID_MODEL.md)).
* **Candidate calendar intervals.** 20, 30, 45, 60, 90 and 120 days, filter changed at the site's limit.
* **Frozen commit.** The commit of the test run goes into `ENV.txt`, with the command line.

### 3. Policies

| Policy | What it is | Run on |
|---|---|---|
| `twin` | Health estimator and advisor; under C1 and C2 the wash planner books the cheapest allowed slot | Test, all constraint sets |
| `calendar_30d` | The reference fixed before gate 5 | Test, all constraint sets |
| `calendar_tuned` | The candidate interval with the highest mean net margin over the 10 tuning seeds, chosen per load pattern and per constraint set (C2 uses the C1 interval). This is the fair calendar a careful operator could pick, and the primary baseline | Test, all constraint sets |
| Hindsight calendar | For each test plant, the best candidate interval chosen after the fact. It shows how good any fixed calendar could have been on that plant. It is not an upper bound on the twin, which can beat it | Test, C0 only |

A calendar wash that falls on a blocked slot moves to the next allowed one (the simulator refuses it and the harness
asks again at the next step). Calendar policies do not use the planner: that would no longer be a calendar.

Planner settings tuned on the tuning seeds, under C1 only, and then frozen: the look-ahead (2, 4 or 7 days) and nothing
else.

How to run them: `gate5 --policies twin calendar_20d calendar_30d calendar_45d calendar_60d calendar_90d
calendar_120d`. With several calendars, `summary.json` gives `calendar_means_usd`, `best_calendar` (on the tuning
seeds, the interval to freeze as `calendar_tuned`) and `hindsight` (the twin against each plant's best interval).

### 4. Statistics

* For each plant i, the paired gain d_i = net margin of `twin` minus net margin of the baseline, in USD per year.
* Report the mean gain with a **95 % interval** from the t-distribution (n − 1 degrees of freedom), and alongside it a
  95 % percentile bootstrap interval (10 000 resamples, fixed seed) as a check on skew. Report plants won, the median,
  minimum and maximum. 95 % throughout; the 90 % intervals in the older site runs are not reused.
* With 30 plants, the spreads seen on the development seeds (standard deviation of the gain 9k to 28k USD a year)
  give a half-width of about 3.5k to 10.5k USD.
* No correction is made for the three load patterns; the decision rule below asks for agreement across them instead.

### 5. Decision rules, stated in advance

**RQ2 (C0, `twin` against `calendar_tuned`).**

* *Supported* if the lower end of the 95 % t-interval is above zero in at least two of the three load patterns, and
  the mean gain is positive in all three.
* *Refuted* if the upper end of the 95 % t-interval is below zero in at least two patterns.
* *Inconclusive* otherwise. If the t and bootstrap intervals disagree on the sign of the lower end in a pattern, that
  pattern counts as not above zero.

**RQ3 (C1 and C2, `twin` against `calendar_tuned` under the same constraints).** The same rule, applied to each
constraint set separately. The cost of a constraint (gain under C0 minus gain under C1 or C2, per plant) is reported
with its 95 % interval but has no pass mark. Also reported: washes deferred, refusals, and how long due washes waited.

Secondary (reported, not decided on): `twin` against `calendar_30d`, and the share of the hindsight calendar's gain
over `calendar_30d` that the twin reaches.

### 6. Sensitivity

After the main run, on test seeds 2001 to 2010, C0, `twin` against `calendar_tuned`: the stress cases `export_gas`
(the weak case on main), `fast_fouling`, `slow_fouling` and `poor_wash`. Report where the gain disappears. The night
crew sensitivity (Phase 10, step 3: `--crews day_and_night_crew` against `day_crew`) is reported separately and does not
enter the decision.

Site case (Phase 11), also reported separately and not part of the decision: the same comparison on test seeds 2001
to 2010, C0, with `--climate hassi_rmel` (real station temperatures, 794 m air pressure and reported dust days at
Hassi R'Mel, Algeria; [SITE_CLIMATE.md](../physics/SITE_CLIMATE.md)). About 25 more core-hours.

### 7. Compute and conduct

Measured on 2026-12-14 (one core, 30 days, seed 101, daily cycle): a twin run takes 189 s and a calendar run 57 s, so
a simulated year is about 0.64 core-hours for the twin and 0.19 for a calendar.

| Part | Runs | Core-hours |
|---|---|---|
| Tuning: 6 intervals × 10 seeds × 3 patterns × 2 constraint sets (C0, C1) | 360 calendar | about 70 |
| Tuning: planner look-ahead, 3 settings × 10 seeds × 3 patterns, C1 | 90 twin | about 60 |
| Test C0: twin and 6 intervals × 30 seeds × 3 patterns | 90 twin, 540 calendar | about 160 |
| Test C1 and C2: twin, 30 d, tuned × 30 seeds × 3 patterns × 2 | 180 twin, 360 calendar | about 185 |
| Sensitivity: 4 cases × 10 seeds × 3 patterns, twin and tuned | 120 twin, 120 calendar | about 100 |

About 475 core-hours for tuning and test, 575 with the sensitivity (the earlier estimate of 360 was too low). On
GitHub Actions, split by pattern and constraint set, that is a few hours of wall time; on one PC with 8 cores it is
several nights.

The tuning run is `.github/workflows/research-tuning.yml` (15 jobs: calendars per load pattern and constraint set,
planner look-ahead per load pattern and setting via `gate5 --planner-horizon-h`). Its summary job writes
`docs/validation/research/tuning/` with `tuning.json`, the choices made by `python -m turbineiq.validation.tuning`.

The test run is `.github/workflows/research-test.yml`: `python -m turbineiq.validation.research_test plan` turns
`tuning.json` into 72 jobs (1,710 runs), and its `report` step applies the decision rules of section 5 and writes
`docs/validation/research/test/` (`decisions.json`, one `summary.json` per group).

Conduct: the tuning run finishes and its choices are written into this file before the test run starts. A crashed
run is rerun with the same seed. A bug found after the test run is fixed, documented, and all test runs are repeated;
both results are reported. Raw results are committed as on main: `summary.json`, `runs.jsonl`, `ENV.txt`.

## Phases mapped to the questions

| Phase | Serves | Recommendation |
|---|---|---|
| 8a. Grid model (PR 30) | RQ3 | Merge. It supplies the grid events that block or force outages |
| 8b. Grid API and web panel | Demo | Later |
| 8c. Unity switchyard | Demo | Last |
| 9a. Wash log and crew availability (thin) | RQ3 | Next after 8a: a record of each wash (when, who, how long) and a crew calendar that says when a wash can start. Nothing else from field service is needed for the thesis |
| 9b/9c. Work orders, crews in Unity, UI | Demo | Last |
| 10. Grid- and crew-aware wash planning | RQ2, RQ3 | The main result. The advisor picks the best allowed slot; run the protocol above for RQ2 (unconstrained) and RQ3 (constrained) |
| Unity and UI polish for 8 to 10 | Demo | After the Phase 10 result is written up |
| 11a. Hassi R'Mel site climate and shared dust days | RQ2, RQ3 (site case) | Done first, because it is small: it places the generic plant at a real Algerian site without changing the protocol |
| 11b. Hybrid solar–gas extension | RQ4 (proposed), extension chapter or future work | After the Phase 10 result. See below |

Order: merge 8a, then 9a, then 10 with the protocol, then the write-up, then polish. Phase 11b only starts once the
RQ2 and RQ3 results are written up.

## Phase 11: a desert site and a hybrid solar–gas extension

**Why.** Hassi R'Mel, Algeria, runs the country's first integrated solar combined cycle: about 150 MW, of which
roughly 20 to 25 MW is solar steam from parabolic troughs added to the steam cycle behind two gas turbines (figures
from public descriptions; check the primary sources before citing them). The plant sits in the same hot, dusty
climate that drives the fouling this twin estimates. It gives the thesis a real, local setting, and points to a
problem the twin is well placed for: the same dust storm soils the mirrors, loads the inlet filters and fouls the
compressors, while all three cleanings compete for one crew, demineralised water and grid outage windows.

**11a. Site climate and shared dust (done, small).** `plant.site_climate` adds a `hassi_rmel` climate fitted to ten
years of station reports (NOAA ISD 604591, 2015 to 2024): the seasonal and daily temperature cycle, the air pressure at
794 m, and the share of days with dust reported in each month. `plant.dust` turns that into seeded dust days that
speed up filter loading and compressor fouling together, with the same total dust in a year. `gate5 --climate
hassi_rmel` runs any comparison there. Without the option nothing changes.

An optional filter penetration factor ([FILTER_PENETRATION.md](../physics/FILTER_PENETRATION.md)) lets the filter
decide how much of that dust reaches the compressor: its efficiency rises as the dust cake forms, and the fouling rate
is the dust-day multiplier times `(1 - efficiency) / (1 - reference)`. A fresh filter then lets about three times the
reference dust through, so an early filter change costs compressor fouling. Off by default and not used by the
protocol.

**11b. Hybrid extension (later, proposed).** Four steps, each usable on its own:

1. *Filter change and wash as one decision (small).* The advisor prices the compressor fouling a filter change brings
   when the penetration factor is on, so it can hold a filter change or pair it with a wash. Advisor change and tests
   only.
2. *PV-driven inlet cooling.* Solar output peaks in the same hours that hot air costs the turbine the most. Size a PV
   field and chiller against the output recovered, with the inlet-cooling model the real-data check already uses.
3. *Mirror or panel soiling from the same dust days.* Add one soiling state per solar field, driven by `plant.dust`,
   a cleanliness factor on the solar output, and mirror cleaning as a crew job that uses water. Large: months, and
   synthetic like the grid model.
4. *Joint cleaning planner.* Widen the Phase 10 planner from "when to wash the compressor" to "which to clean first
   (mirrors, filters or compressor) with one crew and limited water", priced in lost MW and money. Medium, once step 3
   exists.

### RQ4 (proposed, extension chapter). Does joint cleaning of a hybrid solar–gas plant pay?

Does joint, condition-based cleaning of a hybrid solar–gas plant (mirrors, inlet filters and compressors, driven by one
dust record and sharing crews, water and grid outages) earn more than a separate calendar for each?

| | |
|---|---|
| **Metric** | As RQ2, on the whole plant: net margin per year including solar output, paired per plant; plus water used and crew hours |
| **Baseline** | A calendar per asset (mirrors, filters, compressor) under the same crew, water and grid constraints, intervals tuned on tuning seeds as in RQ2 |
| **Evidence** | None. 11a supplies the dust days and the filter penetration factor; steps 3 and 4 of 11b are needed before any run |
| **Conditions** | Only after the RQ2 and RQ3 results are written up. A literature check comes first, before any novelty claim |

**Out of scope.** A full ISCC twin (heat-recovery boiler, steam turbine, solar field) needs a steam-cycle model and
new calibration data; the 6B.03 calibration would not carry over. It stays future work, with Hassi R'Mel as the
worked example. There is no public operating data from that plant, so any such model would be synthetic.

## Limits to state in the thesis

- **The plant is simulated.** Fouling rates, wash recovery, prices and action costs are assumptions. Only the filter
  behaviour comes from real data (UCI 551). The dollar gains are a comparison between policies on the same simulated
  plants, not a forecast of savings at a real site.
- **Twin and plant share a model family.** The simulator and the twin both use the TESPy 6B.03 model. Gate 4 tests
  one parameter mismatch; a stronger, structural mismatch is not tested. This favours the twin and should be said.
- **No dynamic core.** Main has no transient engine model. The grid model in Phase 8a is quasi-steady with 15 to
  30 minute steps: no inertia, governor lags or shaft-speed effects. It is suitable for planning when a unit can be
  taken off line, not for claims about grid dynamics or frequency response.
- **The site climate is fitted, not replayed.** The Hassi R'Mel case uses smooth seasonal and daily cycles fitted to
  station reports, real monthly dust-day frequencies, and an assumed factor linking a dust day to faster fouling. Heat
  waves, single storms and humidity are not replayed hour by hour.
- **Grid and crew signals are synthetic.** Event timing and crew calendars are generated, not taken from an operator.
- **The real unit is not a 6B.03.** UCI 551 is a larger machine without timestamps or a maintenance log; only scale
  factors and the site profile carry over.
- **One maintenance decision.** Only offline compressor washes and filter changes are optimised. Online washing,
  hot-section wear and outage planning are out of scope.
