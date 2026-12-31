# Plan: what fouling costs the grid, and what wash timing can recover

**Status (31 Dec 2026): done. Tuned and tested once, verdict inconclusive ([result](../validation/research/grid-test/README.md)).** The
supervisor accepted the wider thesis scope and the author gave the go-ahead on 31 Dec 2026. The plan was frozen at commit
0da9452, before the tuning; only the tuned intervals and the status changed since. The two earlier final tests stay
as they are and are never repeated.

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
| Limits | A day crew (07:00 to 19:00, weekdays) and refused outages: `day_crew` and `tight_grid`, as in case C2 of the first test |
| Load | `constant` (base load) and `daily_cycle` (part load at night) |
| Length and prices | Two years, the first test's prices |
| Twin | Settings of the second test (`--whole-cycle --planner on`), unchanged. No new wash rule |
| Peak hours | June to August, 12:00 to 20:00 on the simulator's UTC clock, which is 13:00 to 21:00 in Algeria. **Assumed**: the 2026 national record came at [14:30 on 19 August](https://fr.allafrica.com/stories/202608200392.html). Every run stores its energy by month and 4 h block, so another window can be read later without a new run |

The grid calendar is synthetic: outages refused on 25 % of summer days and 5 % of others, two planned and two unplanned
line outages a year. It stands for one unit on one line, not for the Algerian network.

## Policies

| Policy | Role |
|---|---|
| Twin with planner | Under test |
| Tuned calendar | Main comparison. Best margin of 20, 30, 45, 60, 90 and 120 days on the tuning plants, per load pattern, asking for the wash at 08:00, inside the crew's shift |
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
rises while the margin is clearly below zero in a pattern, the result is reported as a trade, not as a win.

## Plants and size

| Set | Seeds | Runs | Core-hours, rough |
|---|---|---|---|
| Tuning | 5001 to 5010 | 6 calendars x 10 plants x 2 patterns = 120 | 45 |
| Main case, run once | 6001 to 6030 | 3 policies and the no-fouling reference x 30 x 2 = 240 | 145 |
| Sensitivity, same start | 6001 to 6010 | up to 220 | 130 |

No earlier run used these seeds. The core-hours are scaled from the estimates made for the
first test.

## Sensitivity, reported apart and never part of the verdict

The supervisor has not yet confirmed the peak hours, the wash cost, the stop length or the use of a synthetic grid. They
are assumptions here, and these cases cover other values. Ten plants each, twin against the tuned calendar.

| Case | Change |
|---|---|
| Other peak windows | 12 to 16, 16 to 20 and 16 to 24 UTC, and all day, from the main runs |
| `night_crew` | A night crew as well, so a wash can avoid the peak hours altogether |
| `dear_wash` | A wash costs 30k USD in place of 15k. The calendar keeps its interval |
| `long_stop` | A wash stops the unit for 24 h in place of 8. That does not fit in one shift, so this case has grid limits only. All six calendars are run, and the twin is also compared with the one that turns out best on these plants |

## Conduct

1. The tuning runs once and writes `calendar_tuned` for each load pattern (`docs/validation/research/grid-tuning/`).
2. The test runs once with those intervals (`docs/validation/research/grid-test/`). The result is published whatever it
   is. Failed jobs are run again with the same seeds; a finished run is never replaced.
3. **Tuned intervals** ([runs](../validation/research/grid-tuning/)): 45 days in `constant`, 7k USD a year ahead of 30 days
   on average, and 60 days in `daily_cycle`, 5k ahead of 90 days.
4. Code: `turbineiq.validation.grid_study` and `.github/workflows/grid-study.yml`.

## Known limits, to be stated with the result

* Twin and plant share a model family, which favours the twin.
* The planner works with one flat power price. It is not told that peak hours are worth more.
* The 8 h wash stop is optimistic against published figures. A longer stop would cost more peak energy.
* The question was written after both final tests were known.
* With a day crew, an 8 h wash always takes one 4 h step of the peak hours. The twin can only move it to another day, or
  wash less often in summer. The night-crew case shows what that costs.
