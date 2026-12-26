# Test run results: RQ2 and RQ3

The one-shot test run of the [research protocol](../../project/RESEARCH_ROADMAP.md#evaluation-protocol-for-rq2-and-rq3),
launched on 25 Dec 2026 with every setting frozen (commit be76e1e). All 1,710 two-year runs finished, with no job
rerun. The decisions were recomputed from `test/*/runs.jsonl` with a separate script and agree.

**Outcome: both questions are inconclusive by the rules fixed in advance.** The twin did not earn measurably more than
a fixed calendar that had been tuned on similar plants, with or without crew and grid limits. It clearly beat the
30-day calendar without constraints. Everything here is simulated: these are differences between policies on the same
simulated plants, not savings at a real site.

## Decisions

Mean gain of the twin over `calendar_tuned`, thousand USD a year, with the 95 % t-interval. 30 plants
(seeds 2001 to 2030). For scale, a plant's margin is about 4.8 to 6.0 million USD a year.

| Constraint set | `constant` | `dust_season` | `daily_cycle` | Decision |
|---|---|---|---|---|
| C0, none (RQ2) | +2.6 (−0.7 to +5.8) | −1.0 (−5.3 to +3.3) | **−4.1 (−7.3 to −1.0)** | Inconclusive |
| C1, day crew (RQ3) | −1.0 (−4.4 to +2.3) | −3.4 (−7.8 to +0.9) | +0.8 (−3.1 to +4.7) | Inconclusive |
| C2, day crew and tight grid (RQ3) | −0.8 (−4.1 to +2.5) | −2.9 (−7.6 to +1.8) | +1.9 (−1.5 to +5.3) | Inconclusive |

* No pattern has an interval above zero. One is below zero: daily cycling without constraints, where the twin lost to
  the 60-day calendar and won 10 plants of 30.
* In C0 `constant` the bootstrap interval is just above zero (+0.2 to +6.1) and the t-interval is not. The protocol
  counts that as not above zero.
* "Inconclusive" is the protocol's word. The intervals are narrow, so a gain over a tuned calendar larger than about
  6,000 USD a year (0.1 % of the margin) is unlikely in any of the nine cases.

### Against the 30-day calendar (secondary, no decision)

| Constraint set | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| C0 | +17.1 (+12.4 to +21.7) | +10.9 (+5.1 to +16.7) | +40.6 (+34.2 to +47.0) |
| C1 | +9.0 (+4.3 to +13.8) | +4.1 (−1.1 to +9.2) | +52.1 (+45.5 to +58.7) |
| C2 | +8.6 (+4.0 to +13.2) | +3.9 (−0.3 to +8.1) | +51.8 (+44.8 to +58.8) |

Against the 60-day calendar, which earlier project material quotes, there are runs for all patterns under C0 only:
+14.8 (+7.6 to +22.0), +12.2 (+4.3 to +20.1) and −4.1 (−7.3 to −1.0), a mean of +7.6 (+2.6 to +12.7). The last is the
tuned calendar itself. So the twin beat 60 days on average, but lost to it under daily cycling.

Under C0 the twin reached 98 % (`constant`), 73 % (`dust_season`) and 88 % (`daily_cycle`) of what the best interval
picked per plant after the fact would have gained over 30 days, without any tuning runs.

### Cost of the constraints

Gain under C0 minus gain under the constraint, per plant, thousand USD a year. The tuned calendar differs between C0
(60 days) and C1/C2 (90 days) in `daily_cycle`, so that column mixes both effects.

| | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| C1 | +3.6 (+2.7 to +4.6) | +2.4 (+0.1 to +4.7) | −4.9 (−8.2 to −1.7) |
| C2 | +3.4 (+2.4 to +4.3) | +1.9 (−2.6 to +6.4) | −6.0 (−9.0 to −3.0) |

## The one-year score, reported beside the decision

The protocol was changed before the test run from the margin of the first 365 days to the rolling year, because the
old score charged every unconstrained calendar for a wash on day 360 ([why](../../project/RESEARCH_ROADMAP.md#8-changes-to-the-protocol)).
On the old score the same runs would read:

| Constraint set | `constant` | `dust_season` | `daily_cycle` | Same rule |
|---|---|---|---|---|
| C0 | +10.7 (+6.4 to +14.9) | +7.5 (+2.0 to +12.9) | +9.4 (+6.3 to +12.5) | Supported |
| C1 | +5.2 (−1.2 to +11.7) | +2.2 (−5.0 to +9.5) | +11.7 (+6.5 to +17.0) | Inconclusive |
| C2 | +1.0 (−5.2 to +7.2) | −5.6 (−13.0 to +1.7) | +13.5 (+8.5 to +18.5) | Inconclusive |

So the score decides RQ2. The C0 "supported" should not be quoted as a finding: it is what the day-360 wash produces.

## Sensitivity (10 plants, C0 unless stated, no decision)

| Case | vs `calendar_tuned`: `constant` | `dust_season` | `daily_cycle` | vs 30 days, mean of the three patterns |
|---|---|---|---|---|
| Slow fouling | +23.4 (+16.8 to +30.0) | +18.7 (+9.1 to +28.3) | +18.0 (+14.0 to +21.9) | +84.4 (+73.8 to +95.0) |
| Fast fouling | +41.5 (+28.2 to +54.9) | +25.5 (+8.1 to +42.9) | +2.8 (−4.7 to +10.3) | +4.6 (+2.3 to +6.9) |
| Export-price gas | +58.7 (+35.2 to +82.2) | +68.0 (+46.1 to +90.0) | +15.4 (−12.3 to +43.1) | +0.6 (−9.6 to +10.9) |
| Poor wash recovery | −7.8 (−10.7 to −5.0) | −12.0 (−18.9 to −5.1) | +2.0 (−0.9 to +4.9) | +15.3 (+6.8 to +23.7) |
| Hassi R'Mel climate | −2.7 (−7.5 to +2.1) | −10.8 (−20.3 to −1.3) | −7.9 (−12.7 to −3.1) | +17.4 (+8.1 to +26.7) |
| Day and night crew (C1 calendars) | −0.8 (−4.3 to +2.7) | −6.5 (−16.8 to +3.8) | +5.8 (−2.6 to +14.2) | +18.0 (+10.8 to +25.1) |

* When fouling or prices differ from what the calendar was tuned for, the twin adapts and the calendar does not. With
  slow fouling it washed 2 to 4 times a year, with fast fouling or dear gas 8 to 12.
* That is a gain over a calendar tuned for *other* conditions. No calendar was retuned for the stress cases. For fast
  fouling and dear gas the 30-day calendar was close to the twin, so a retuned calendar would probably close most of
  the gap. For slow fouling no longer interval was run, so this is not known.
* The twin lost where washes recover little and in the Hassi R'Mel climate. In both it washed less often than the
  tuned calendar. Why it does so is not established.

## What this supports

* **Supported:** without constraints, condition-based washing beats a 30-day calendar in all three load patterns
  (secondary comparison), and under crew and grid limits in two of three.
* **Suggested, on 10 plants per case:** when fouling is slower or faster, or gas is dearer, than the calendar was tuned
  for, the twin adjusts without retuning and earns more than that calendar on average. It is not always best: with
  export-price gas and daily cycling the 30-day calendar earned 17.6k more (−38.4k to +3.3k).
* **Not supported:** that it earns more than a well-tuned fixed calendar.

## Limits

* Twin and plant share a model family, which favours the twin.
* Without constraints a calendar wash starts at midnight. At base load a morning start would earn a calendar roughly
  4,000 USD a year more (surrogate estimate), which favours the twin in `constant` and `dust_season`; on a cycling
  unit midnight is the cheapest time.
* `calendar_tuned` had 60 simulated two-year runs per pattern on plants like the test plants. A real operator
  has no such runs, so it is a strong baseline.
* The settings were changed on development seeds before the freeze. The test seeds are now used and cannot carry
  another confirmatory claim: any improved advisor needs new seeds and a new protocol.
