# Grid study: result of the one test run

**Verdict: inconclusive.** The twin did not deliver more energy in summer peak hours than a calendar tuned for the same
site and limits, in either load pattern. Everything is simulated, on a synthetic grid. The rules were fixed in the
[plan](../../../project/GRID_STUDY_PLAN.md) before the run. The run is never repeated.

460 of 460 runs, first attempt, from commit 83ea1e5, seeds 6001 to 6030: [runs](runs.jsonl), [report](report.json),
[versions](ENV.txt). The main numbers were also recalculated from the runs without the project's code, and they match.

## What fouling takes in the peak hours (June to August, 12:00 to 20:00 UTC)

Mean of 30 plants, per summer, against the same plant without fouling (24,918 MWh).

| Policy | `constant` | `daily_cycle` |
|---|---|---|
| Twin | −839 MWh (3.4 %) | −952 MWh (3.8 %) |
| Tuned calendar (45 and 60 days) | −821 MWh (3.3 %) | −925 MWh (3.7 %) |
| 30-day calendar | −803 MWh (3.2 %) | −803 MWh (3.2 %) |

With the twin, fouling and its washes cost 400k USD a year in `constant` and 276k in `daily_cycle`, and add about 1 % to
CO2 per MWh.

## Twin minus tuned calendar, per year, 95 % intervals

| Measure | `constant` | `daily_cycle` |
|---|---|---|
| **Peak energy, MWh (decisive)** | −18 (−47 to +12) | −27 (−68 to +13) |
| Margin, k USD | −0.1 (−2.3 to +2.1) | −0.7 (−3.8 to +2.5) |
| CO2, kg/MWh | −0.05 (−0.27 to +0.17) | +1.00 (+0.77 to +1.23) |
| Washes | +0.2 (−0.2 to +0.6) | −1.4 (−1.7 to −1.1) |

A gain above about 13 MWh, 1.5 % of what fouling takes, is unlikely. The 30-day calendar delivered 35 and 149 MWh more
than the twin at the peak and earned 19.0k and 59.9k USD less.

## Sensitivity, ten plants, not part of the verdict

Twin minus calendar: peak energy in MWh; margin in k USD a year.

| Case | `constant` | `daily_cycle` |
|---|---|---|
| Night crew as well | −38 (−121 to +45); −1.7 (−6.5 to +3.1) | +83 (+14 to +151); +3.3 (−2.5 to +9.2) |
| Wash at 30k USD | −93 (−191 to +6); +22.9 (+14.1 to +31.6) | −159 (−230 to −88); +41.3 (+30.7 to +51.9) |
| 24 h stop, old interval | −9 (−90 to +71); +11.1 (+4.5 to +17.8) | +53 (−12 to +119); +18.8 (+9.9 to +27.7) |
| 24 h stop, best interval on these plants (60 and 90 days) | +123 (+50 to +196); −6.5 (−10.3 to −2.6) | −75 (−149 to −1); −1.0 (−6.5 to +4.6) |

The calendar keeps its interval in the dear-wash case, so that gain is over a calendar made for another cost. Intervals
are not corrected for the number of comparisons.

## Limits

* Twin and plant share a model family, which favours the twin.
* The planner has one flat power price and is not told that peak hours are worth more.
* The unit runs the same way by day in both patterns, so for peak energy they are not independent evidence: the 30-day
  calendar gives identical peak energy in both.
* Peak hours, wash cost and stop length are assumptions. The question was written after both final tests were known.
