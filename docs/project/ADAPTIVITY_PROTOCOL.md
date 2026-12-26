# Protocol draft: does the twin adapt when conditions change?

**Status (26 Dec 2026): draft. Nothing below has been run, no test seed has been used, and the run needs the
author's go-ahead.** The first test run stays in the thesis whatever happens here
([results](../validation/research/RESULTS.md)): RQ2 and RQ3 were inconclusive, a tie with a well-tuned calendar.

## The claim under test

A wash calendar is tuned for expected conditions. When a plant's fouling, wash recovery or prices turn out
different, a twin that measures the loss and prices it as it goes earns more net margin than that calendar, without
being retuned.

This is not the claim that a twin beats the best calendar for the conditions it meets. That comparison is reported
beside the result.

**How this claim was chosen.** After the first test run was known. Its sensitivity runs on seeds 2001 to 2010 showed
gains over the unadjusted calendar with slow or fast fouling and export prices, and losses with poor wash recovery.
So the claim comes from data already seen, and only new plants can test it. The thesis has to say so.

## What "conditions change" means here

Each plant draws its own conditions, once, on top of its usual seeded draws. They hold for the whole run. The calendar
was tuned for the nominal ones. This models a plant that differs from what was planned for, not a change halfway
through a run.

| Condition | Nominal | Drawn from | Basis |
|---|---|---|---|
| Fouling speed | 1 | 0.5 to 2 times, log-uniform | Range of the existing stress cases |
| Fouling depth | 1 | 0.5 to 1.5 times, log-uniform | Range of the existing stress cases |
| Share of fouling a wash leaves | 8 to 25 % | half the plants 8 to 25 %, half 30 to 50 % | Includes the case where the twin lost |
| Gas price | 2.85 USD/GJ | 2.85 to 8 USD/GJ, log-uniform | Base case to the export case |
| Power price | 50 USD/MWh | 11 GJ/MWh times the gas price, plus 12 to 40 USD/MWh, log-uniform | Keeps the unit worth running |
| Direct cost of a wash | 15k USD | 10k to 30k USD, log-uniform | Up to the dear-wash case |

These ranges are **assumptions**, not measurements. They span the stress cases already in the code. Field sources
disagree enough that a wide range is reasonable, but they do not fix its ends: Meher-Homji, Bromley and Stalder
([2013](https://turbolab.tamu.edu/wp-content/uploads/2018/08/METS2Tutorial5.pdf)) cite fouling that levels off after
1,000 to 2,000 hours, and say a correct offline wash restores nearly all the lost output. That makes the 30 to 50 %
residual a pessimistic case. *To do before freezing: check both statements against the paper itself, and look for
measured spreads between units.*

## Policies

| Policy | What it knows | Role |
|---|---|---|
| `twin` | Its sensors, the actual prices. Whole-cycle wash rule and planner on ([MAINTENANCE_ADVISOR.md](../physics/MAINTENANCE_ADVISOR.md)), settings frozen before the run | |
| `calendar_nominal` | The best interval for nominal conditions | Baseline A |
| `calendar_price_aware` | The nominal interval rescaled for the actual prices: T = T0 · √(K / K0), where K is the cost of a wash (direct cost plus margin lost off line) over the margin lost at full nominal fouling. It does not know the fouling | Baseline B, the strictest practical one: prices are public, so a careful operator would do this |
| `calendar_robust` | One interval, the best on average over plants with drawn conditions | Secondary |
| Hindsight calendar | The best interval for each plant, after the fact | Reference only |

**Wash hour.** All calendars start at 08:00 in `constant` and `dust_season`, and at midnight in `daily_cycle`, inside
its part-load period. The first run washed at midnight everywhere, which cost the calendars 5k to 10k USD a year at
steady load and favoured the twin.

## Seeds

| Set | Seeds | Use |
|---|---|---|
| Tuning, nominal | 1001 to 1010 | `calendar_nominal`. Candidates 20, 30, 40, 50, 60, 75, 90 and 120 days |
| Tuning, drawn conditions | 1101 to 1120 | `calendar_robust`, same candidates |
| Test | 3001 to 3060 | Run once |

Seeds 2001 to 2030 are spent. The conditions come from a separate random stream, so the plant behind a seed stays
the same.

## Score, statistics and decision

Score, load patterns, site profile and intervals are those of the first protocol
([sections 2 and 4](RESEARCH_ROADMAP.md#2-what-is-fixed-before-the-test-run)): two years, rolling-year net margin,
paired per plant, 95 % t-interval checked with a bootstrap. No crew or grid limits.

A comparison is **positive** if the interval is above zero in at least two of the three load patterns and the mean is
positive in all three. It is **negative** if the interval is below zero in at least two patterns.

* *Supported:* positive against baseline A **and** baseline B.
* *Partly supported:* positive against A but not B. The text must then say that updating the calendar for prices
  does as well, as far as this test can tell.
* *Refuted:* negative against A.
* *Inconclusive:* anything else.

Always reported beside the verdict, without a pass mark:

* The twin against `calendar_nominal` on the same 60 plants **under nominal conditions**. This is the tuned-calendar
  comparison of the first run, with a fair wash hour.
* The twin against `calendar_robust`, and against the hindsight calendar (seeds 3001 to 3020).
* Good-wash and poor-wash plants separately, and the plants where the twin loses.

## What to expect

From a reduced model (one fouling state, deterministic weather, no estimator), so direction and size only. Twin minus
calendar on development plants with drawn conditions, thousand USD a year:

| Against | Plants | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|---|
| `calendar_nominal` | 15 | +39 ± 22 | +29 ± 23 | +19 ± 13 |
| `calendar_robust` | 15 | +39 ± 22 | +33 ± 22 | +24 ± 14 |
| `calendar_price_aware` | 15 | +26 ± 15 | +23 ± 20 | +12 ± 10 |
| Hindsight calendar | 15 | +0 ± 2 | −3 ± 5 | −2 ± 5 |

The gain comes from finding roughly the right interval without being told, not from beating a calendar that already
has it. Against baseline B the spread between plants was about 19k to 35k USD, so 60 plants give a half-width of
about 5k to 9k. The wide ranges create much of the gain, so its size says little about a real plant.

## Compute

About 900 core-hours, by the per-year costs of the first run: 360 twin runs, up to about 1,000 test calendar runs and
720 tuning runs, two years each. It needs new workflows, because the old ones refuse to run again.

## Before the run

1. Check the whole-cycle rule with the full twin. It has only been checked on a fast approximation.
2. Review of this protocol, then build and test the harness: drawn conditions, wash hour, price-aware calendar, report.
3. Freeze the ranges, the advisor settings and the calendars in a commit.
4. The author's go-ahead.

## Limits

Simulator only, with assumed fouling and prices. The twin shares its turbine equations with the simulated plant, so
model error is not tested here. Conditions do not change during a run, and the twin is told the prices.
