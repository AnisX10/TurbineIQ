# Second test run: a twin on plants its calendar was not tuned for

Run once on 27 and 28 Dec 2026 under the [frozen protocol](../../project/ADAPTIVITY_PROTOCOL.md): 60 unseen plants
(seeds 3001 to 3060), two simulated years each, 1,980 runs, none missing. Files: [runs, decisions and
environment](adaptivity-test/).

## Verdict: supported

> When a plant's fouling, wash recovery and prices differ from those its wash calendar was tuned for, the twin earns
> more on average than that calendar, and more than the same calendar updated for the actual prices, without being
> retuned. This holds for simulated plants over the assumed ranges.

Averaged over the assumed ranges; the size of the gain depends on them and is not an estimate for a real plant.

**The first result stands beside it.** Where the calendar is tuned for the very conditions the plant has, the twin shows
no clear advantage, here as in the [first run](RESULTS.md). Do not shorten the verdict to "the twin beats calendars" or
"adapts when conditions change": conditions differ between plants, and nothing changes during a run.

## The decisive comparison: calendar B, updated for the plant's prices

Twin minus calendar B, thousand USD a year:

| Load pattern | Mean | 95 % t interval | 95 % bootstrap | Against zero | Median | Plants won |
|---|---|---|---|---|---|---|
| `constant` | **+10.9** | +5.3 to +16.5 | +5.8 to +16.6 | above | +4.5 | 35 of 60 |
| `dust_season` | **+10.0** | +3.7 to +16.3 | +4.1 to +16.4 | above | +4.7 | 38 of 60 |
| `daily_cycle` | **+7.5** | +2.4 to +12.7 | +2.6 to +12.8 | above | +3.8 | 36 of 60 |

No load pattern is below zero. The gain is **small: about 0.13 % of the margin.** It is also uneven. The twin loses to B on
22 to 25 of the 60 plants, depending on the pattern: it wins in all three on 21 plants and loses in all three on 9. The
largest single gain is +106k and the largest loss −36k.

A few plants do not decide the sign (checked after the run, not part of the decision). Without the six best plants of each
pattern the means are +5.6, +3.9 and +2.6.

## Calendar A, never updated (not to be quoted alone)

Part of this gain is only knowing the prices, which calendar B knows too.

| Load pattern | Mean | 95 % t interval | 95 % bootstrap | Against zero | Median | Plants won |
|---|---|---|---|---|---|---|
| `constant` | +21.3 | +12.8 to +29.8 | +13.2 to +29.9 | above | +8.6 | 40 of 60 |
| `dust_season` | +20.3 | +10.1 to +30.6 | +10.7 to +30.8 | above | +2.7 | 31 of 60 |
| `daily_cycle` | +18.1 | +10.8 to +25.4 | +11.2 to +25.6 | above | +12.8 | 41 of 60 |

## Nominal conditions, tuned calendar (secondary)

The comparison the first run could not decide, on the same 60 plants without the drawn conditions. The protocol promises
it in the abstract and the conclusion:

| Load pattern | Mean | 95 % t interval | 95 % bootstrap | Against zero | Plants won |
|---|---|---|---|---|---|
| `constant` | +1.3 | −0.8 to +3.3 | −0.4 to +3.5 | unclear | 23 of 60 |
| `dust_season` | −0.4 | −3.0 to +2.1 | −2.7 to +2.1 | unclear | 25 of 60 |
| `daily_cycle` | +1.1 | −1.5 to +3.7 | −1.3 to +3.7 | unclear | 35 of 60 |

## Other calendars (no pass mark)

| Twin minus | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| Robust calendar, tuned across drawn conditions | +21.3 (+12.8 to +29.8) | +20.3 (+10.1 to +30.6) | +14.3 (+7.2 to +21.3) |
| Best of the eight calendars for each plant, in hindsight | **−5.6** (−7.6 to −3.6) | **−9.7** (−12.6 to −6.8) | **−4.4** (−8.0 to −0.7) |

The robust calendar is the same as A in the first two patterns (40 days). The hindsight calendar is not available to
anyone in advance. It shows what the twin still leaves on the table.

## Where the gain over B comes from (no pass mark)

Small groups, not corrected for looking at several. Differences between the groups were not tested.

| Plants | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| Good washes (30) | +10.9 above | +8.8 above | +9.9 above |
| Poor washes (30) | +10.8 above | +11.2 above | +5.1 unclear |
| Gas cheaper (31) | +8.3 above | +8.9 unclear | +10.6 above |
| Gas dearer (29) | +13.7 above | +11.2 above | +4.2 unclear |
| Slow fouling (24) | +14.4 above | +13.1 above | +1.6 unclear |
| Fast fouling (36) | +8.5 above | +7.9 unclear | +11.5 above |

The plants where the twin loses are listed in [decisions.json](adaptivity-test/decisions.json).

## What has to be said with it

* **The claim was chosen after the first test run**, and so were the ranges. New plants keep this test clean but do
  not undo that choice.
* **The wash rule changed on the way.** The first new rule failed its check. The protocol then said to use the old
  settings; that was dropped for one last round with a narrower rule, committed before its runs and checked on fresh
  plants ([history](../../project/ADAPTIVITY_PROTOCOL.md#choosing-the-wash-rule)).
* **Simulator only.** Fouling and prices are assumed, and the twin shares its turbine equations with the simulated plant,
  so model error is not tested. The twin and calendar B are told the prices.
* No crew or grid limits. Nothing here says the gain survives them.

## How it was checked

The report was rerun from the committed runs with an identical result. A separate script, without the report's code,
rebuilt every score from energy, fuel and jobs (within 1 USD), picked calendars A and B again (the same for all 60 plants in
all patterns), and got the same means, t intervals and win counts. Its bootstrap, with other random numbers, agrees
to within 0.4k.
