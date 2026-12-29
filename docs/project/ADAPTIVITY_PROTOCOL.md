# Protocol: a twin on plants its calendar was not tuned for

**Status (28 Dec 2026): done. The test ran once, and the claim is [supported](../validation/research/ADAPTIVITY_RESULTS.md).**
Averaged over the assumed ranges; the size of the gain depends on them
and is not an estimate for a real plant.
The protocol was frozen on 27 Dec 2026, before the tuning and the test, on the author's go-ahead. Only this status and
the tuning result were added since. The new wash rule did not pass its first check; a narrower rule passed the
[last round](#the-last-round) and went to the test. Seeds 1001 to 1010 had also tuned the first run's calendars. The first
test run stays in the thesis ([results](../validation/research/RESULTS.md)): RQ2 and RQ3 were inconclusive against a
well-tuned calendar, with a clear loss in one case (unconstrained daily cycling, −4.1k USD a year, −7.3k to −1.0k).

## The claim under test

> When a plant's fouling, wash recovery and prices differ from those its wash calendar was tuned for, the twin earns
> more on average than that calendar, and more than the same calendar updated for the actual prices, without being
> retuned. This holds for simulated plants over the assumed ranges.

Conditions differ between plants and stay constant during each run. The short form "adapts when conditions change"
promises more than that and should not be used for this result: nothing changes partway. A change on a seeded day would
earn the word, but needs work on the advisor, and is left for later.

**How this claim was chosen.** After the first test run was known. Its sensitivity runs on seeds 2001 to 2010 showed
gains over the unadjusted calendar with slow or fast fouling and export prices, and losses with poor wash recovery. The
ranges below were also set after that. New plants keep the test itself clean, but they do not undo either choice. The
thesis has to say so.

## Conditions

Each plant draws its own, once, on top of its usual seeded draws, and keeps them in all three load patterns
(`gate5 --stress drawn`). The draws use a random stream of their own, so the plant behind a seed stays the same.

| Condition | Nominal | Drawn from |
|---|---|---|
| Fouling speed | 1 | 0.5 to 2 times, log-uniform |
| Fouling depth | 1 | 0.5 to 1.5 times, log-uniform |
| Share of fouling a wash leaves | 8 to 25 % | even seeds 8 to 25 %, odd seeds 30 to 50 %, so exactly half each |
| Gas price | 2.85 USD/GJ | 2.85 to 8 USD/GJ, log-uniform |
| Power price | 50 USD/MWh | 11 GJ/MWh times the gas price, plus 12 to 40 USD/MWh, log-uniform |
| Direct cost of a wash | 15k USD | 10k to 30k USD, log-uniform |

**These ranges are a design choice, not measurements.** They span the stress cases already in the code. Three of the
four cases run on the first test's plants (slow fouling, fast fouling, export prices) are ones where the twin had
already gained; poor wash recovery is the one where it lost, and gets half the plants. Gas prices only go up from
nominal, which raises the value of washing well. Wide ranges create much of any gain, so its size depends on them.

## Policies

| Policy | What it knows | Role |
|---|---|---|
| `twin` | Its sensors and the actual prices. Wash rule chosen [below](#choosing-the-wash-rule) | |
| A: nominal calendar | Best interval for nominal fouling and nominal prices | The calendar nobody updated |
| **B: updated calendar** | Best interval for nominal fouling and the **actual** prices | **The decisive comparison.** Prices are public, so a careful operator would do this |
| Robust calendar | One interval, best on average over plants with drawn conditions | Secondary |
| Hindsight calendar | Best interval for each plant, after the fact | Reference only |

* **Candidates:** 20, 30, 40, 50, 60, 75, 90 and 120 days, chosen per load pattern by the highest mean score over the
  tuning plants; a tie goes to the shorter.
* **How B is chosen:** a calendar never looks at a price, so its run does not depend on prices. Each run stores its
  rolling-year energy, fuel, washes and filter jobs, from which its score follows at any prices (`gate5.reprice`). For
  each test plant, the nominal tuning runs are repriced at that plant's prices and the best mean wins
  (`adaptivity.updated_calendar`). B is therefore tuned as well as A is, with no formula in between.
* **Fixed beforehand:** A, B and the robust calendar all use intervals that follow from the tuning runs alone. Only the
  hindsight row looks at the test plant's own eight runs.
* **Wash hour:** 08:00 in `constant` and `dust_season`, midnight in `daily_cycle`, inside its part-load period. The
  first run washed at midnight everywhere, which cost the calendars 5k to 10k USD a year at steady load.

## Choosing the wash rule

The twin runs either with the **new** settings (`--whole-cycle --planner on`) or the **old** ones of the first test run
(neither). Everything else in the advisor and planner is as in the frozen commit. Every run records both settings.

The choice is made once, on development seeds 401 to 410, which nothing has used before: two years, three load
patterns, nominal and drawn conditions (five poor-wash plants), both rules, 120 twin runs with the full estimator.

* **Go** if the mean gain of new over old, averaged over the load patterns, is positive under nominal conditions and
  under drawn ones, and none of the six cases is below zero (t and bootstrap 95 % intervals both under zero).
* **Otherwise the old settings run in the test.** No third variant is tried on these seeds.

*Seen before this rule was written:* surrogate runs on seeds 301 to 330, and the full twin on one plant for one year
(seed 301: +10.6k USD in `constant`, −2.3k in `daily_cycle`;
[details](../physics/MAINTENANCE_ADVISOR.md#whole-cycle-rule-development-check-26-dec-2026)). None of the runs above.

**Outcome (26 Dec 2026): no go.** All 120 runs finished ([results](../validation/research/adaptivity-dev/)). New
minus old, thousand USD a year, ten plants, 95 % t interval:

| | `constant` | `dust_season` | `daily_cycle` | Mean |
|---|---|---|---|---|
| Nominal conditions | +2.2 (−1.0 to +5.4) | +4.8 (+0.1 to +9.5) | **−2.9 (−4.7 to −1.0)** | +1.4 |
| Drawn conditions | +10.9 (−2.5 to +24.4) | +15.1 (−2.9 to +33.2) | −1.1 (−8.0 to +5.8) | +8.3 |

Both means are positive, but daily cycling under nominal conditions is clearly below zero, and the rule allows no such
case. As written above, the old settings would now run in the test. That fallback was dropped the same day, as follows.

### The last round

**What changed and why (26 Dec 2026, committed before any run below).** The author chose one more development round
instead of the fallback. No tuning or test seed of this protocol has been simulated, so the test itself stays clean, but
this does break a commitment made beforehand. The thesis has to say so, with the no-go result above. The reason: with
the old settings, support against calendar B is uncertain ([forecast](#what-to-expect)). The idea for the narrower rule
came from seeing the results on seeds 401 to 410, so those seeds cannot confirm it.

**The split rule.** The new whole-cycle rule and the planner's choice of hour at steady load; the old settings when the
unit cycles.

* The advisor decides from the **load it measures**, never from the name of the load pattern. The unit counts as
  cycling if at least 8 h of the last 168 h were at part load (inlet guide vanes closed by more than 0.5°), counted as
  the share of its readings.
* **Mixed operation counts as cycling**, so one night shift a week already means the old settings. A single odd reading
  does not. A unit that stops cycling changes rule about a week later, without losing its records.
* The flags stay `--whole-cycle --planner on`. The runs on seeds 401 to 410 used the unsplit rule under the same
  flags, at commit 338fc2b.

**The check** (`adaptivity-rule.yml`): development seeds 411 to 430, which nothing has used before, half with poor
washes, two years each.

| Runs | Purpose |
|---|---|
| Split rule and old settings, `constant` and `dust_season`, nominal and drawn, 20 plants: 160 twin | The decision |
| Both on `daily_cycle`, 4 plants, nominal and drawn: 16 twin | That a cycling unit is recognised and left alone |
| Old settings on `daily_cycle`, drawn, the other 16 plants, and all eight calendars under drawn conditions: 16 twin, 480 calendar | The forecast |

*Go* needs all of these. Daily cycling is left out of the gains, because there the split rule is the old one by design:

* nominal conditions: the gain over the old settings, averaged over the two steady patterns plant by plant, is above
  zero (both 95 % intervals);
* drawn conditions: the same average is positive. It is not asked to be clear, because the spread between plants is
  several times larger there;
* none of the four cases is below zero;
* on `daily_cycle`, both twins wash on the same days and score the same to the dollar.

**Started 26 Dec 2026**, after review, from the commit that adds this line.

**If it fails, the old settings run in the test, or there is no test. This is the last development round:** no other
rule is tried before the test, whatever the result.

**The forecast.** The same runs give the twin against calendars A and B on 20 plants under drawn conditions, with the
full simulator on both sides. A and B are picked with the reduced model, because the real choice needs the tuning runs.
Every pick was committed before the round started
([list](../validation/research/adaptivity-estimate/forecast_calendars.json),
[script](../validation/research/adaptivity-estimate/forecast.py)). In `daily_cycle` the forecast uses the
old-settings runs, because the split rule is the same there; after a no-go it uses them everywhere.
It has no pass mark, but the launch question to the author must show it. If the mean gain over B is not positive in at
least two of the three load patterns, the recommendation will be not to run the test. Even after a go, support is
uncertain.

**Outcome (27 Dec 2026): go. The split rule runs in the test.** All 672 runs finished, none failed
([results](../validation/research/adaptivity-rule/)). Split rule minus old settings, 20 plants, thousand USD a year,
95 % t interval:

| | `constant` | `dust_season` | Mean of both |
|---|---|---|---|
| Nominal conditions | +3.0 (+0.8 to +5.2) | +5.0 (+2.5 to +7.5) | **+4.0 (+2.0 to +6.0)** |
| Drawn conditions | +8.2 (+2.7 to +13.8) | +9.1 (−0.4 to +18.6), unclear | **+8.7 (+1.5 to +15.8)** |

The four cycling plants were unchanged, in both conditions. The forecast from these runs is under
[What to expect](#what-to-expect).

## Seeds

| Set | Seeds | Use |
|---|---|---|
| Development | 7, 51, 101 to 108, 301 to 330, 401 to 410, 411 to 430 | Designing and choosing the wash rule |
| Tuning, nominal | 1001 to 1010 | Calendars A and B |
| Tuning, drawn conditions | 1101 to 1130 | Robust calendar |
| Test | 3001 to 3060 | Run once, with drawn and with nominal conditions |

Seeds 2001 to 2030 are spent. The reduced model below used the two tuning sets, never a test seed.

## Score, statistics and decision

Site profile, load patterns, score (two years, rolling-year net margin) and paired statistics are those of the first
protocol ([sections 2 and 4](RESEARCH_ROADMAP.md#2-what-is-fixed-before-the-test-run)). No crew or grid limits.

Each of A and B gets its own result:

* a load pattern is **above** (or **below**) zero only if the t and the bootstrap 95 % intervals both are;
* **positive:** above zero in at least two patterns, and a positive mean in all three;
* **negative:** below zero in at least two patterns;
* **unclear:** anything else.

Read from the top; the first row that fits applies:

| Against A | Against B | Verdict, in these words |
|---|---|---|
| any | negative | *Refuted.* A calendar updated for prices earns more than the twin (if A is negative too: and so does the calendar nobody updated) |
| negative | positive or unclear | *Refuted.* The calendar nobody updated earns more than the twin |
| positive | positive | *Supported* |
| positive | unclear | *Partly supported.* The twin beats the unadjusted calendar; no advantage is shown over updating it for prices |
| unclear | positive or unclear | *Inconclusive* |

Asking for both needs no correction for multiple tests; it only makes support harder to reach.

Every verdict carries this sentence: *averaged over the assumed ranges; the size of the gain depends on them and is
not an estimate for a real plant.*

**Reporting, promised now:**

* The gain over B is the headline. The gain over A is never quoted alone, because part of it is just knowing the
  prices.
* The abstract and the conclusion also give the mean, sign and interval of the twin against the tuned calendar **under
  nominal conditions**, on the same 60 plants, labelled secondary. This is the comparison that was inconclusive in the first run.
* For A and for B, all three load patterns are shown with the mean, both intervals, and whether they are above zero,
  below zero or unclear. Any pattern below zero is named next to the verdict, because two good patterns and one clear
  loss read only as "unclear".
* Also reported, without a pass mark: the robust and hindsight calendars; good-wash and poor-wash plants separately;
  the gain over B against gas price and fouling speed; the plants where the twin loses.

## Conduct

The rules of [section 7](RESEARCH_ROADMAP.md#7-compute-and-conduct) of the first protocol apply. In detail:

* **Order:** first the wash rule results are committed, then the tuning runs, then its calendars are committed, then the
  test runs. The tuning refuses to start without the wash rule results. The test refuses to start if the code, the
  package versions, the site profile or the workflow itself changed since the tuning, or if the plant, the advisor or the
  gate 5 harness changed since the last round.
* **Once:** starting the last round, the tuning or the test pushes a `STARTED.txt` to the branch. After that, neither a rerun of the whole workflow nor
  a new push can start it again. All run on the working branch only.
* **A start that never ran:** if the plan job failed after claiming and no run job ever started, `STARTED.txt` may be
  removed, in a commit that links that workflow run.
* **No early look:** job logs show counts only, no money. The jobs' files can be downloaded from GitHub, so this part
  rests on discipline: nobody opens one before the summary job has found every run.
* **A crashed run** is run again with the same seed ("Re-run failed jobs"). A run that crashes twice is treated as a bug.
  No plant is ever dropped.
* **A bug that affects the runs** is fixed and documented, and all test runs are repeated, with the author's go-ahead and
  both results reported. Any fix under `src` means tuning again too, and a fix to the plant, the advisor, the turbine model
  or gate 5 means the wash rule check again as well. The old results folders are moved aside, not deleted, which also
  clears the way for the new start.
* **A bug in the report only:** the complete runs are saved before the report reads them. The report is fixed,
  documented, and applied to those same runs. Nothing is simulated again.
* **No verdict** unless every run is there.

## What to expect

From a reduced model ([script, table and output](../validation/research/adaptivity-estimate/)): one fouling state,
deterministic weather, no estimator, its own copy of the new wash rule. Direction and size only. Twin minus calendar,
30 development plants with drawn conditions, thousand USD a year, ± the 95 % t half-width:

| Against | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| A, nominal calendar | +26 ± 10 | +20 ± 11 | +15 ± 9 |
| **B, updated calendar** | **+21 ± 9** | **+14 ± 9** | **+8 ± 6** |
| B, poor-wash plants only | +17 ± 13 | +6 ± 12 | +6 ± 10 |
| Hindsight calendar | −2 ± 2 | −9 ± 4 | −3 ± 5 |
| Tuned calendar, nominal conditions | +4 ± 2 | +1 ± 3 | +1 ± 1 |

This assumed the whole-cycle rule in all three patterns; the split rule keeps the old one on `daily_cycle`.

**Forecast from the last round (27 Dec 2026).** Full simulator on both sides, split rule, seeds 411 to 430, drawn
conditions, calendars A and B fixed beforehand:

| Against | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| A, nominal calendar | +21 ± 17 | +22 ± 21 | +17 ± 15 |
| **B, updated calendar** | **+14 ± 12** | **+12 ± 15** | **+12 ± 12** |
| B, without the plant with the largest gain (427) | +9 ± 8 | +7 ± 10 | +8 ± 8 |
| B, plants won | 14 of 20 | 9 of 20 | 13 of 20 |
| Best of the eight calendars for each plant, in hindsight | −3 ± 3 | −7 ± 5 | −2 ± 6 |

The mean over B is positive in all three patterns, so the recommendation is to run the test. Three cautions:

* **A few plants carry the mean.** The median gain over B is +4, −1 and +5. Plant 427 alone gains 92k to 114k.
  "More on average" is what the claim says, and all that it could say.
* A and B were picked with the reduced model. The test picks them from the tuning runs, and a better pick would lower
  the gain. On these 20 plants, A was also the best of the eight fixed intervals in every pattern.
* Resampling these 20 plants, with their mean uncertain, gives about a 9 in 10 chance of a positive result against B
  with 60 plants. That assumes the test plants and calendars behave like these. It is a guide, not a promise.

The gain comes from finding roughly the right interval without being
told; against a calendar that already has it, the twin gains little or loses. The spread against B was 15k to 24k USD in
the reduced model and 25k to 32k with the full twin, so 60 plants give a half-width of about 6k to 8k.

## How it runs

| Step | Workflow | Runs (two years each) | Writes |
|---|---|---|---|
| Wash rule, first check | done, workflow removed | 120 twin | `docs/validation/research/adaptivity-dev/` |
| Wash rule, last round | `adaptivity-rule.yml` | 192 twin, 480 calendar | `adaptivity-rule/`, with `rulecheck.json` |
| Tuning | `adaptivity-tuning.yml` | 960 calendar | `adaptivity-tuning/`, with `tuning.json` |
| Test | `adaptivity-test.yml` | 360 twin, 1,620 calendar | `adaptivity-test/`, with `decisions.json` |

About 1,450 core-hours for tuning and test at the first run's cost per simulated year, 150 for the
first wash rule check and about 430 for the last round.

`python -m turbineiq.validation.adaptivity` plans the jobs, picks the calendars and applies the decision rules. The
report refuses to give a verdict if a run is missing, doubled or does not belong, or if its length, score, site,
conditions, prices, wash hour, wash rule or look-ahead (96 h) is not the one written here. The frozen calendars, every
plant's calendar B and the wash rule decision are recomputed from their committed runs before the first test job starts.
The last round, tuning and test use fixed [package versions](../validation/research/adaptivity-constraints.txt); the first
wash rule check did not.

The longest calendar job of the first run took 283 minutes for 30 two-year runs on GitHub's runners. Here a calendar job
holds 20, so about 190 minutes against a limit of 350.

## Before the run

1. The development check above, and its go or no-go. Done: no go. Then the last round: go.
2. A review of the workflows and the report. Done.
3. The author's go-ahead. Given on 27 Dec 2026, for both the tuning and the test. Then the settings and ranges are frozen in a commit, the tuning runs, its calendars are
   committed, and the test runs once.

**Tuning result (27 Dec 2026).** All 960 runs finished ([results](../validation/research/adaptivity-tuning/)), committed
before the test was started:

| Calendar | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| A, tuned under nominal conditions | 40 days | 40 days | 75 days (60 days is 47 USD a year behind) |
| Robust, tuned under drawn conditions | 40 days | 40 days | 60 days |

Calendar B is worked out per plant from the nominal runs. The test was started from the commit that adds this table.

## Limits

Simulator only, with assumed fouling and prices. The twin shares its turbine equations with the simulated plant, so
model error is not tested here. Conditions do not change during a run. The twin and calendar B are told the prices.
