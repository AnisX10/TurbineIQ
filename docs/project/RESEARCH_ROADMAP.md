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

**After the test run (26 Dec 2026), the second half does not hold as written.** The twin beat a 30-day calendar
under steady load and daily cycling, but not a well-tuned one ([results](../validation/research/RESULTS.md)). A second
run tested a different claim, chosen on 26 Dec 2026: when a plant's fouling, wash recovery and prices differ from those
its wash calendar was tuned for, the twin earns more on average than that calendar, and more than the same calendar
updated for the actual prices, without being retuned ([protocol](ADAPTIVITY_PROTOCOL.md)). **Supported**, for simulated
plants ([results](../validation/research/ADAPTIVITY_RESULTS.md)): +7.5k to +10.9k USD a year over the updated calendar.
Averaged over the assumed ranges; the size of the gain depends on them and is not an estimate for a real plant. The result above stays reported beside it.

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
| **Result** | Inconclusive on 30 fresh seeds: +2.6k, −1.0k and −4.1k USD a year against the tuned calendar; +17.1k, +10.9k and +40.6k against 30 days. The calendars washed at midnight, which flatters the first two of each ([results](../validation/research/RESULTS.md)). The 8 seeds on main were used while fixing the advisor (filter smoothing after the 7 Dec loss, then the low-load hold), so they are now development seeds and should not carry the final claim |

### RQ3. Does the advantage survive grid and crew constraints?

When washes can only happen when the grid allows the unit off and a crew is available, does condition-based timing
still beat a calendar that faces the same constraints, and what do the constraints cost?

| | |
|---|---|
| **Metric** | Same as RQ2, plus the cost of each constraint (gain unconstrained minus gain constrained), washes deferred or refused, and how long recommendations waited |
| **Baseline** | The same calendars under the same constraints: a calendar wash that falls on a blocked day moves to the next allowed slot |
| **Evidence before the test run** | The low-load wash hold (daily cycling) is a first, single-constraint version: holding a due wash for the next part-load period raised the gain against both calendars |
| **Result** | Inconclusive under both constraint sets: between −3.4k and +1.9k USD a year against the tuned calendar, every interval across zero ([results](../validation/research/RESULTS.md)) |

## Evaluation protocol for RQ2 and RQ3

**Status (26 Dec 2026): test run finished, RQ2 and RQ3 both inconclusive ([results](../validation/research/RESULTS.md)).
The protocol was changed on 22 Dec after an audit, after the first tuning run and before any test seed was run. See [changes to the protocol](#8-changes-to-the-protocol).**

Fixed on 2026-12-14, before any tuning or test run. Anything below that changes after a test result has been seen is
reported as a change, with the reason and both results.

### 1. Seeds: three disjoint sets

| Set | Seeds | Used for |
|---|---|---|
| Development | 7, 51, 101 to 108, 301 to 315 | Everything on main so far (gate 5, site runs, stress, the advisor fixes). Never used again for a claim |
| Tuning | 1001 to 1010 | Choosing the calendar interval and the planner settings (below). Results reported in an appendix only |
| Test | 2001 to 2030 | The final comparison. Run once, with the settings frozen |

A seed fixes one plant (fouling speed and depth, wash recovery, filter loading, dust season), its sensor noise, its
crew absences and its grid calendar, so every policy faces the same plant and the comparison is paired.

### 2. What is fixed before the test run

* **Plant and economics.** The UCI 551 site profile (`docs/validation/gate5-site/site.json`), placeholder prices as on
  main, 730 days, 4 h steps, load patterns `constant`, `dust_season` and `daily_cycle`.
* **Advisor and planner.** The settings on main at the frozen commit, with no change after tuning. The planner's
  look-ahead is 96 h, its default. It is not tuned (section 8, change 2).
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

How to run them: `gate5 --days 730 --rolling-year --policies twin calendar_20d calendar_30d calendar_45d calendar_60d calendar_90d
calendar_120d`. With several calendars, `summary.json` gives `calendar_means_usd`, `best_calendar` (on the tuning
seeds, the interval to freeze as `calendar_tuned`) and `hindsight` (the twin against each plant's best interval).

### 4. Statistics

* **Score of a run:** its mean net margin over every 365-day window of the two simulated years (366 windows, `gate5
  --rolling-year`), in USD per year. Each window has all four seasons, and no policy gains or loses by when its last
  wash falls.
* For each plant i, the paired gain d_i = score of `twin` minus score of the baseline.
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

Measured on 2026-12-14 (one core, 30 days, seed 101, daily cycle), a simulated year is about 0.64 core-hours for the
twin and 0.19 for a calendar. Every run is two years. The first tuning run took up to 271 minutes for 60 calendar-years
on a four-core runner, so jobs hold 5 seeds.

| Part | Runs (two years each) | Core-hours |
|---|---|---|
| Tuning: 6 intervals × 10 seeds × 3 patterns × 2 constraint sets (C0, C1) | 360 calendar | about 140 |
| Test C0: twin and 6 intervals × 30 seeds × 3 patterns | 90 twin, 540 calendar | about 320 |
| Test C1 and C2: twin, 30 d, tuned × 30 seeds × 3 patterns × 2 | 180 twin, up to 360 calendar | up to 370 |
| Sensitivity: 4 stress cases, the site and the night crew × 10 seeds × 3 patterns; twin, 30 d, tuned | 180 twin, up to 360 calendar | up to 370 |

The number of test runs depends on the tuning choices, because a tuned interval of 30 days is not run twice. With the
frozen choices no tuned interval is 30 days, so it is the full 1,710
(`python -m turbineiq.validation.research_test plan docs/validation/research/tuning/tuning.json --count`).

The tuning run is `.github/workflows/research-tuning.yml` (12 jobs). Its summary job writes
`docs/validation/research/tuning/` with `tuning.json`, the choices made by `python -m turbineiq.validation.tuning`.

The test run is `.github/workflows/research-test.yml` (144 jobs). `python -m turbineiq.validation.research_test plan`
turns `tuning.json` into jobs, and refuses choices made with another score. `report` applies the decision rules of
section 5 and writes `docs/validation/research/test/` (`decisions.json`, one `summary.json` per group). It gives no
verdict unless every plant is there, and the workflow commits nothing until all runs are in.

Conduct: the tuning run finishes and its choices are written into this file before the test run starts. A crashed
run is rerun with the same seed. A bug found after the test run is fixed, documented, and all test runs are repeated;
both results are reported. Raw results are committed as on main: `summary.json`, `runs.jsonl`, `ENV.txt`.

### 8. Changes to the protocol

Made on 2026-12-22 after an audit, with the first tuning results known and no test seed run.

**Change 1: two years and a rolling-year score, instead of the net margin after 365 days.** All six candidate
intervals divide 360, so every calendar without constraints washed on day 360 (180 of 180 tuning runs), paid for it in
full and had five days to earn it back. That wash costs about 15,000 USD, as much as the gains being tested, and it
favoured the twin. Crew delays pushed it out of the year for some intervals and not for others, so it also distorted
the choice of `calendar_tuned` under C1.

*What had been seen when this score was chosen.* The gains had been looked at, so this is not a blind choice:

* The 365-day gains of the twin over `calendar_tuned` on the ten tuning seeds under C1: +8.0k (`constant`), −0.4k
  (`dust_season`) and +9.6k USD a year (`daily_cycle`). The tuning had no twin runs under C0.
* Estimates from a fast surrogate (a table of the turbine model, with the true health in place of the estimator) on
  the same seeds: 359, 365 and 1,095 day runs; two years averaged over the end date; and the rolling year, computed
  once it was written. The last form was picked because it recovers a calendar's steady cost in a synthetic check,
  which end-date averaging did not.
* On that surrogate the rolling year *lowers* the twin's gain over the best calendar: +4.8k, −8.0k and +0.8k USD a year
  under C0, against about +17k, −2k and +16k on the 365-day score. The change makes RQ2 and RQ3 harder to support.

*Both scores are reported.* The net margin of the first 365 days of the same runs is put through the same rule and
published beside the decision (`one_year_score` in `decisions.json`), whichever way it goes. The decision is taken on
the rolling year only. The one-year figures use the calendars tuned on the rolling year.

**Change 2: the planner's look-ahead is fixed at 96 h and not tuned.** With 48, 96 and 168 h all 30 tuning plants had
identical wash days. With the day crew, 08:00 on a weekday is the only possible start and every such slot is forecast to
cost the same, so the earliest one always wins. Under C1 the planner therefore only books the first allowed slot; it
optimises only when a line outage is announced (C2).

**Change 3: the advisor's overdue rule.** The advisor could go months without a wash after a dust season: fouling
levels off, so its score stopped growing just below the cost of a wash (tuning seed 1008: washes on days 54 and 256). A
wash is now also due once the unit has run as long as its earlier cycles at a loss that justified washing then
([MAINTENANCE_ADVISOR.md](../physics/MAINTENANCE_ADVISOR.md)). The flaw was found on a tuning seed; the fix was designed
and checked on development seeds only: 7, 51, 101 to 108, and 301 to 315, which were added to the development set on
2026-12-22 for this check. Its one setting, the factor on the usual cycle length, was picked from 1, 1.25 and 1.5 for
the largest gain in `dust_season` on those seeds (in the surrogate). It favours the twin in that pattern.

**Correction: the code now follows section 5.** A pattern counts as above zero only if the t and bootstrap intervals
agree. The cost of each constraint, the hindsight share and the waits are part of the report. These were in the
protocol from the start but missing from the code.

**First tuning run (17 Dec, commit 1e28958), superseded.** Kept in `docs/validation/research/tuning-one-year/`. Its
choices, on the 365-day score, were:

| Load pattern | `calendar_tuned` C0 | `calendar_tuned` C1 and C2 | Look-ahead |
|---|---|---|---|
| `constant` | 45 d | 30 d | 96 h (tie) |
| `dust_season` | 45 d | 30 d | 96 h (tie) |
| `daily_cycle` | 60 d | 60 d | 96 h (tie) |

**Second tuning run (22 Dec, commit 04a6d5e), the one in force.** All 360 two-year runs finished
(`docs/validation/research/tuning/`). The frozen choices, on the rolling-year score, with the lead over the runner-up
(mean and standard error of the paired difference over the 10 tuning seeds, USD a year):

| Load pattern | `calendar_tuned` C0 | Lead C0 | `calendar_tuned` C1 and C2 | Lead C1 |
|---|---|---|---|---|
| `constant` | 45 d | 10.8k ± 3.2k over 60 d | 45 d | 10.1k ± 4.7k over 30 d |
| `dust_season` | 45 d | 10.5k ± 3.3k over 60 d | 45 d | 8.3k ± 4.1k over 30 d |
| `daily_cycle` | 60 d | 3.5k ± 2.5k over 90 d | 90 d | 0.05k ± 2.4k over 60 d |

Under C1, 60 and 90 days are a tie in `daily_cycle`; the rule (highest mean) picks 90 and is applied as written. The
30-day choices of the first run came from the 365-day score: on the first year of these same runs, 30 days is again
first under C1 in `constant` and `dust_season`.

**Settings frozen.** With this change the advisor and planner settings are final. The calendar
intervals were tuned last, on the new score. No setting changes before the test run.

**Known asymmetry, not fixed before the run:**

* Without constraints a calendar wash starts at midnight, because the run does. On a cycling unit that is the cheapest
  time. At base load an 08:00 start would earn a calendar roughly 4,000 USD a year more (surrogate model, 10 tuning
  seeds), which favours the twin there. This is to be stated with the results. *Added after the test run: the effect was
  larger, about 5,500 USD for 45 days and 10,000 USD for 30 days, and the RQ2 verdict is sensitive to it
  ([results](../validation/research/RESULTS.md#the-calendars-wash-hour-matters)).*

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
| 11b. Hybrid solar–gas extension | Extension chapter or future work | After the Phase 10 result. See below |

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

**11b. Hybrid extension (later, proposed).** Three steps, each usable on its own:

1. *PV-driven inlet cooling.* Solar output peaks in the same hours that hot air costs the turbine the most. Size a PV
   field and chiller against the output recovered, with the inlet-cooling model the real-data check already uses.
2. *Mirror or panel soiling from the same dust days.* Add one soiling state per solar field, driven by `plant.dust`.
3. *Joint cleaning planner.* Widen the Phase 10 planner from "when to wash the compressor" to "which to clean first
   (mirrors, filters or compressor) with one crew and limited water", priced in lost MW and money.

Possible question for that chapter: *does joint, condition-based cleaning of a hybrid solar–gas plant beat separate
calendars when dust, crews, water and the grid are shared?* A literature check comes first, before any novelty claim.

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
- **The filter does not protect the compressor in the model.** Dust speeds up filter loading and fouling together, but a
  fresh and a loaded filter let the same share through, so changing a filter never costs or saves compressor fouling. An
  optional version was drafted (PRs 36 and 37) and left out: it nearly doubled the average fouling rate, made it three times
  faster for good with the real unit's filter profile, and priced a filter change just before a wash at almost nothing although the new
  filter keeps letting more dust through after the wash. Its filter efficiencies were assumed, with no data to check them.
- **Grid and crew signals are synthetic.** Event timing and crew calendars are generated, not taken from an operator.
- **The real unit is not a 6B.03.** UCI 551 is a larger machine without timestamps or a maintenance log; only scale
  factors and the site profile carry over.
- **One maintenance decision.** Only offline compressor washes and filter changes are optimised. Online washing,
  hot-section wear and outage planning are out of scope.
