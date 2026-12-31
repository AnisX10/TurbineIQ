# Plan: what fouling costs the grid, and what wash timing can recover

**Status (31 Dec 2026): draft. Nothing is frozen, no code is written and no run has started.** It waits for the
supervisor's agreement on the wider thesis scope and the author's go-ahead. The two final tests stay as they are and are
never repeated.

## Questions

1. **What does fouling cost when the grid needs power most?** Output lost in summer peak hours, fuel and CO2 per MWh,
   for each wash policy against the same plant without fouling.
2. **How much of it can wash timing recover within grid limits?** The twin with its planner against a calendar tuned
   for the same site and limits.

A small or negative answer to question 2 is a result, and it is the likely one: under crew and grid limits the first
test was inconclusive, and in the Hassi R'Mel climate the twin did worse than the tuned calendar in two of three load
patterns ([results](../validation/research/RESULTS.md)).

## What is simulated

| Item | Choice |
|---|---|
| Site | Hassi R'Mel climate (`--climate hassi_rmel`), which brings its own dust days |
| Limits | `day_crew` and `tight_grid`, as in case C2 of the first test |
| Load | `constant` (base load) and `daily_cycle` (part load at night) |
| Length and prices | Two years, the first test's prices |
| Twin | Settings of the second test, unchanged. No new wash rule |
| Peak hours | June to August, 12:00 to 20:00 plant time (two 4 h steps). **Assumed**: the 2026 national record came at 14:30 on 19 August. To be confirmed |

The grid calendar is synthetic: outages refused on 25 % of summer days and 5 % of others, two planned and two unplanned
line outages a year. It stands for one unit on one line, not for the Algerian network.

## Policies

| Policy | Role |
|---|---|
| Twin with planner | Under test |
| Tuned calendar | Main comparison. Best margin of 20, 30, 45, 60, 90 and 120 days on the tuning plants, per load pattern, asking for the wash at 08:00, inside the day crew's shift |
| 30-day calendar | Common practice reference, as in the first test |
| No fouling | The same plant with fouling set to zero. Reference for question 1, not a policy |

## Measures

| Measure | Role |
|---|---|
| Energy delivered in peak hours, MWh a year | **Main measure**, twin minus tuned calendar |
| Yearly net margin | Reported beside it, always |
| Fuel and CO2 per MWh | Reported |
| Peak hours lost to washes, refused requests, longest wait | Reported |

**Decision rule.** A load pattern counts as above or below zero only when the t and the bootstrap 95 % intervals agree.
*Supported:* above zero in both patterns. *Refuted:* below zero in both. Anything else is *inconclusive*. If peak energy
rises while the margin falls clearly, the result is reported as a trade, not as a win.

## Plants and size

| Set | Seeds | Runs | Core-hours, rough |
|---|---|---|---|
| Tuning | 5001 to 5010 | 6 calendars x 10 x 2 patterns = 120 | 45 |
| Test, run once | 6001 to 6030 | 3 policies and the no-fouling reference x 30 x 2 = 240 | 145 |

No document or code in the repository mentions these seeds. The core-hours are scaled from the estimates made for the
first test. That is a few hours on GitHub if about ten four-core jobs run at once.

## Order

1. Add the measurement: energy and online hours inside the peak window, stored with each run, with tests showing that
   existing results do not change.
2. Review and freeze this page, with the peak hours and the tuned intervals still blank.
3. Run the tuning, write the chosen intervals here.
4. Run the test once, on the author's go-ahead. Publish the result whatever it is.

## Known limits, to be stated with the result

* Twin and plant share a model family, which favours the twin.
* The planner works with one flat power price. It is not told that peak hours are worth more.
* The 8 h wash stop is optimistic against published figures. A longer stop would cost more peak energy.
* The question was written after both final tests were known.

## Open points

1. Should a night crew be part of the main case? The day crew works 07:00 to 19:00, so an 8 h wash in 4 h steps always
   takes one step of peak hours. The planner can then only move a wash to another day. With a night crew it could avoid
   the peak altogether.
2. Are June to August, 12:00 to 20:00, the right peak hours?
3. Is a synthetic grid calendar acceptable to the department?
4. What are a realistic stop length and wash cost?
