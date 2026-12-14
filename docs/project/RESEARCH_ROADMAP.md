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
| **Baselines** | (a) 30-day calendar, the reference fixed before gate 5; (b) the best fixed interval, tuned on separate tuning seeds, which is the fair calendar a careful operator could pick; (c) a hindsight bound (best interval per plant, chosen after the fact) to show how much of the possible gain the twin captures |
| **Evidence on main** | Gate 5 (4 seeds, generic filter): the twin beat the 30-day calendar in all three load patterns, but only the daily-cycle gain had a 95 % interval above zero. With the real UCI 551 filter (8 seeds): +24k to +50k USD a year against 30 days, 90 % intervals above zero; against 60 days, positive after the low-load wash hold but small. A stress test moves one assumption at a time ([MAINTENANCE_ADVISOR.md](../physics/MAINTENANCE_ADVISOR.md), [REAL_DATA_CHECK.md](../validation/REAL_DATA_CHECK.md)) |
| **Remaining** | A final run on **fresh seeds** with the protocol below. The 8 seeds on main were used while fixing the advisor (filter smoothing after the 7 Dec loss, then the low-load hold), so they are now development seeds and should not carry the final claim |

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

Fix these before the final run, in this file, so the result cannot be tuned to the test:

1. **Seeds.** Tuning seeds (for the best calendar interval and any advisor setting) and test seeds are disjoint.
   Report the test seeds only. Aim for 30 test plants per load pattern; at about one core-hour per run that is
   roughly 30 × 3 patterns × 4 policies = 360 core-hours, so run it in CI or overnight on several cores.
2. **Statistics.** Paired differences per plant, mean with a 95 % interval (t-distribution, or bootstrap if the
   gains are skewed), plus plants won. Use 95 % throughout; main currently mixes 95 % (gate 5) and 90 % (site runs).
3. **Decision rule, stated in advance.** For example: "condition-based beats the tuned calendar if the lower end of
   the 95 % interval is above zero in at least two of three load patterns".
4. **Sensitivity.** Rerun the existing stress scenarios on the test seeds, and report where the gain disappears (on
   main, export-gas prices with daily cycling was the weak case).
5. **Raw results committed** as on main: `summary.json`, `runs.jsonl`, `ENV.txt` with commit and command.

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

Order: merge 8a, then 9a, then 10 with the protocol, then the write-up, then polish.

## Limits to state in the thesis

- **The plant is simulated.** Fouling rates, wash recovery, prices and action costs are assumptions. Only the filter
  behaviour comes from real data (UCI 551). The dollar gains are a comparison between policies on the same simulated
  plants, not a forecast of savings at a real site.
- **Twin and plant share a model family.** The simulator and the twin both use the TESPy 6B.03 model. Gate 4 tests
  one parameter mismatch; a stronger, structural mismatch is not tested. This favours the twin and should be said.
- **No dynamic core.** Main has no transient engine model. The grid model in Phase 8a is quasi-steady with 15 to
  30 minute steps: no inertia, governor lags or shaft-speed effects. It is suitable for planning when a unit can be
  taken off line, not for claims about grid dynamics or frequency response.
- **Grid and crew signals are synthetic.** Event timing and crew calendars are generated, not taken from an operator.
- **The real unit is not a 6B.03.** UCI 551 is a larger machine without timestamps or a maintenance log; only scale
  factors and the site profile carry over.
- **One maintenance decision.** Only offline compressor washes and filter changes are optimised. Online washing,
  hot-section wear and outage planning are out of scope.
