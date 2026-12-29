# Phase 5: maintenance advisor and the approval loop

Phase 5 closes the loop. The twin turns its health estimate into money,
recommends when to wash the compressor and when to change the inlet filter,
and, once a person approves, sends the command to the plant simulator. It
then checks whether the wash recovered what it predicted.

```
health estimate ──▶ LossModel (USD/h) ──▶ MaintenanceAdvisor ──▶ recommendation (open)
                                                                     │  person approves
                                                                     ▼  (CLI, recorded with name)
plant simulator ◀── turbineiq/<asset>/commands {"command", "request_id": "rec-<id>"}
       │ accepted
       └──▶ ack ──▶ ingest ──▶ command_log (linked to the recommendation, target = 'simulator')
                         └──▶ advisor: reset loss tracking, learn wash effectiveness
```

## Economics (placeholders)

| Item | Value | Note |
|---|---|---|
| Electricity price | 50 USD/MWh | placeholder |
| Fuel gas price | 2.85 USD/GJ (≈3 USD/MMBtu) | placeholder |
| Offline wash | 15,000 USD + 8 h offline | placeholder |
| Filter change | 40,000 USD + 4 h offline | placeholder |

All prices and costs are in `twin/advisor.py: Economics`. Every
recommendation repeats the figures it used and says they are placeholders.
They need replacing with site values before the advice means anything for a
real unit.

## How the advice is made

1. **Loss model.** At the current ambient, the twin's own TESPy model gives
   how much base-load margin (power revenue minus fuel cost) is lost per
   point of compressor flow, compressor efficiency and turbine efficiency,
   and per mbar of filter ΔP. At 25 °C:
   * 1 % flow costs about 9 USD/h;
   * 1 % compressor efficiency costs about 19 USD/h;
   * 1 mbar of filter ΔP costs about 2 USD/h.

   The values are cached in 5 K ambient bins.
2. **Recoverable loss rate.** The advisor uses only what a wash can recover:
   the compressor health change since the last post-wash level, times the
   expected wash effectiveness. Turbine wear is not recoverable by washing,
   so it is excluded. For the filter it uses measured ΔP above the
   post-change level. Both rates are smoothed over 24 h.
3. **Decision rule.** This is the standard average-cost rule. With L(t) the
   loss rate, t the time since the last action and C the full action cost
   (direct cost plus margin lost while offline), act when

       L(t)·t − ∫₀ᵗ L dt ≥ C

   For a loss that grows linearly, that means acting when the loss triangle
   equals the action cost. Acting at that point minimises the long-run
   average cost per hour.
4. **Overdue rule.** The cost rule can stall. In a dusty period fouling rises fast and
   levels off; with L constant, `L·t − ∫L dt` stops growing, and it can stay just below C
   for months after the dust has gone, although a wash would then last again. So a wash is
   also due once the unit has run as long as its earlier cycles and still loses at least
   what justified those washes (medians over the washes the cost rule asked for;
   `wash_overdue_factor`, 1 by default, 0 turns it off). It needs one earlier wash since
   the advisor started, and does not know when a dusty period ends.
5. **Learning.** Twelve hours after a wash, the advisor compares the
   recovery it predicted with the recovery it observed, and updates its wash
   effectiveness (starting at 0.9, with a 50 % learning rate). Whatever the
   wash did not recover becomes the new reference, so the next cycle counts
   only new fouling.

6. **Whole-cycle rule (new, off by default: `wash_whole_cycle`).** Rule 3 counts only the share of the loss a wash
   recovers, and ignores that a late wash leaves more fouling for the next cycle. Both make it wash too rarely. The
   whole-cycle rule uses the whole loss since the last wash and adds what waiting costs later. With r the share of the
   fouling a wash leaves (learned from the flow before and after each wash) and E = exp(−T/τ), it washes when

       L(T) · [1 + rE / (1 − rE)] · T − ∫₀ᵀ L dt ≥ C

   This is the condition for the lowest average cost of a steady, repeating cycle with fouling that levels off
   exponentially. E comes from the unit's own curve: the loss now over the loss at half the time is 1 + √E. On a steady
   test unit it lands within 0.2 % of the best fixed interval (`tests/test_advisor.py`).

The advisor never acts on its own. It does not raise a second
recommendation of the same kind while one is open. A rejected recommendation
can come back later if the losses keep growing.

## Approving

```bash
python -m turbineiq.twin.health_service          # estimator + advisor
python -m turbineiq.twin.recommendations list
python -m turbineiq.twin.recommendations approve 12 --by "Anis"
python -m turbineiq.twin.recommendations reject 12 --by "Anis"
```

Approving does two things:

* it records the decision, with the person's name and time, in
  `recommendation`;
* it publishes the command to the simulator, with
  `request_id = "rec-<id>"`.

Ingest writes the accepted command to `command_log` with its
`recommendation_id`. There is no route from here to a real control system.

## Gate 5

*These are development results from before the overdue rule below, which is now on by default, and on one-year runs
whose calendars wash on day 360. The final comparisons are the [first](../validation/research/RESULTS.md) and
[second](../validation/research/ADAPTIVITY_RESULTS.md) research test runs.
The development results below also assume desert filter loading, about 3 mbar per 1,000 h, against 0.21 measured on the real unit.*

Each run is one simulated year with telemetry every 4 h. Four seeds are run in each of three environments
(all assumptions):

* `constant`: base load, the same fouling all year;
* `dust_season`: base load, plus a 90-day dust season with faster fouling and filter loading (2 to 4 times);
* `daily_cycle`: base load by day, 30 MW from 20:00 to 08:00, the same fouling all year.

Each seed draws its own plant: fouling speed and depth, wash effectiveness (75 to 92 %), filter loading
speed and, with a dust season, its start and severity. The calendar policies run the same plant and noise,
so every comparison is paired.

* `twin`: the estimator (48 h baseline) feeds the advisor, and the test harness approves each
  recommendation at once.
* `calendar_30d`: washes every 30 days and changes the filter at the common 20 mbar alarm. It is the gated
  reference, chosen before the run.
* `calendar_60d`: the best calendar from the earlier single-seed run, shown for context. Choosing it
  needed hindsight that a real operator would not have.

Net margin comes from the simulator's *true* output and fuel, minus the direct cost of each action. Margin
lost while the unit is offline counts. **The gate passes if the twin beats `calendar_30d` on average over
the seeds in every environment.**

**Twin gain in net margin, USD per simulated year (4 seeds; 95 % interval from a t-distribution with 3
degrees of freedom)**

| Environment | vs calendar_30d: mean | 95 % interval | Seeds won | vs calendar_60d: mean | 95 % interval | Seeds won |
|---|---|---|---|---|---|---|
| constant | **+17,829** | −18,453 to +54,111 | 3 / 4 | +16,175 | −18,891 to +51,241 | 3 / 4 |
| dust_season | **+18,040** | −33,976 to +70,057 | 3 / 4 | +11,284 | −30,812 to +53,381 | 3 / 4 |
| daily_cycle | **+42,103** | +7,302 to +76,904 | 4 / 4 | −2,881 | −17,192 to +11,430 | 2 / 4 |

**What each policy did (mean over the 4 seeds)**

| Environment | Policy | Net margin (USD) | Washes | Filter changes | Filter trips | Offline (h) |
|---|---|---|---|---|---|---|
| constant | **twin** | 6,011,640 | 7.0 | 3.0 | 0 | 68 |
| | calendar_30d | 5,993,810 | 12 | 2.5 | 0 | 106 |
| | calendar_60d | 5,995,465 | 6 | 2.5 | 0 | 58 |
| dust_season | **twin** | 5,878,617 | 7.2 | 4.2 | 0 | 75 |
| | calendar_30d | 5,860,576 | 12 | 4.5 | 0 | 114 |
| | calendar_60d | 5,867,332 | 6 | 4.5 | 0 | 66 |
| daily_cycle | **twin** | 4,763,565 | 5.0 | 2.5 | 0 | 50 |
| | calendar_30d | 4,721,462 | 12 | 2.5 | 0 | 106 |
| | calendar_60d | 4,766,446 | 6 | 2.5 | 0 | 58 |

**Result: pass in all three environments, by the rule fixed before the run.** Read it with care:

* **The gain is small and uncertain.** It is about 0.3 % of a year's margin at base load and 0.9 % with the
  daily cycle. Only the daily-cycle gain over `calendar_30d` has a 95 % interval that excludes zero. Four
  seeds are not enough to show the base-load gains are real.
* **Where it comes from.** The gain comes from washing less often than every 30 days, and at the times the
  measured fouling justifies. The twin washed 4 to 10 times a year depending on the plant: seed 103, whose
  fouling is deepest, 7 to 10 times; seed 101, the shallowest, 4 to 6 times. A well-chosen 60-day calendar does about as well. The twin's value is that
  it does not need to know the right interval in advance, and that it adapts to the plant.
* **Filter.** Filter changes are now about the same for all policies, and no run tripped on filter ΔP. The
  earlier single-seed gain from running the filter dirty, which the 25 mbar cap made look cheap, is gone
  now that the loading curve has no cap and a trip costs a restart.
* **Part load.** With the daily cycle, the twin washed least often (5 a year). That is consistent with
  fouling costing less at night, when the output is held and only the fuel cost rises, which the loss
  model now prices. It roughly ties `calendar_60d` there.
* **Wash effectiveness.** The advisor learned 0.71 to 0.98. This is measured against the fouling since the
  last wash, so it is not directly comparable with the plant's drawn value (the fraction of all fouling
  removed). The low value (0.71, seed 104, daily cycle) suggests part-load samples blur the post-wash
  reading. This is worth checking before relying on the learned value.
* **Same economics.** The calendar policies use the same placeholder economics. Real prices could change
  which policy wins.

The raw results are in [`docs/validation/gate5/`](../validation/gate5): `summary.json`, `runs.jsonl` (one line per run, 36 in
all) and `ENV.txt` (machine, commit `05fa8e7`, command, timing). To reproduce:

    python -m turbineiq.validation.gate5 --seeds 4 --workers 11 --out data/generated/gate5

This took 3.25 h on a 10-core laptop CPU (i5-1235U) with 11 workers. Finished runs are appended to
`runs.jsonl`, so an interrupted run can be started again where it stopped.

### Overdue rule: development check (22 Dec 2026)

Fast surrogate only (a table of the turbine model, the true health plus 0.1 point of noise in place of the estimator),
UCI 551 site profile, two years, rolling-year score, 25 development seeds (7, 51, 101 to 108, 301 to 315). Not a
result: it shows direction and rough size. Gain from switching the rule on, USD a year with a 95 % interval:

| Load pattern | No constraints | Day crew |
|---|---|---|
| `constant` | −50 ± 170 | +90 ± 60 |
| `dust_season` | **+5,500 ± 4,600** (better on 17, worse on 6) | **+5,400 ± 4,100** (18, 5) |
| `daily_cycle` | 0 | +120 ± 270 |

The gain comes from a few plants that went four to six months without a wash (seeds 304 and 306: +39k and +33k). It
can also cost: seed 101 lost 11k. Factors of 1.25 and 1.5 gained less in `dust_season`, so the plain value of 1 was
kept. Against the best of the 30, 45 and 60 day calendars in `dust_season` the twin moves from −2.4k ± 7.6k to
+3.1k ± 5.8k without constraints, and from −5.6k ± 6.8k to −0.2k ± 5.9k with the day crew: still a tie, not a win.

**With the full twin** (real turbine model and estimator, `dust_season`, no constraints, 260 days, net margin), only on
the two plants with the largest surrogate gains, so not a fair sample:

| Seed | Wash days, rule off | Wash days, rule on | Gain, USD |
|---|---|---|---|
| 304 | 43, 256 | 43, 84, 247 | +4,800 |
| 306 | 38, 112, 181, 240 | 38, 74, 111, 147, 205 | +6,300 |

The gain is real on both but much smaller than on the surrogate, and seed 304 still went 163 days without a wash. So the
rule reduces the problem and does not remove it, and the surrogate overstates what it is worth. The settings were
frozen here rather than tuned further.

### Whole-cycle rule: development check (26 Dec 2026)

After the [research test run](../validation/research/RESULTS.md) the wash rule was looked at again. These figures come
from **surrogates**, not the full twin, and from development seeds. They show direction and size and are not results.

*How much can any twin gain?* A reduced model of the simulated plant (one fouling state, linear losses, seeds 301 to
330, no constraints) gives the best possible wash dates by dynamic programming. The calendar is tuned over both interval
and start hour, on the same 30 plants, so it is a strict baseline. USD a year:

| | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| Best calendar | every 40 d at 08:00 | every 35 d at 08:00 | every 65 d at midnight |
| Perfect foresight over the two years, minus that calendar | +5.7k | +14.9k | +4.4k |
| Knows its plant, not the end of the run, sees dust when it comes | +4.0k | +8.2k | +2.1k |

So on these simulated plants even a very good twin can beat a well-tuned calendar by only about 0.1 % of the margin.

*What the new rule gains* over the present one, unmodified gate 5 harness with a table of the turbine model and true
health plus noise, seeds 301 to 315, no constraints, 95 % interval, USD a year:

| | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|
| New rule | +3.9k ± 1.3k | +4.0k ± 3.4k | −2.1k ± 1.2k |
| New rule, and the wash planner picks the hour | +5.6k ± 1.3k | +4.7k ± 3.2k | −0.1k ± 0.9k |

The rule needs the planner on a cycling unit: without it, some washes start late in the low-load period and run into
base load. The rule stays off by default.

*First look with the full twin:* one plant (seed 301), one year, new rule with planner against the present one.
`constant` +10.6k USD (10 washes against 9), `daily_cycle` −2.3k USD (7 against 6). One plant proves nothing either way,
and the first figure is flattered: the present rule washed on day 355, too late to earn that wash back within the year.
The full twin also washed earlier than the surrogate did on the same plant. The proper check, on ten fresh development
plants over two years with a rule fixed beforehand, is in the
[adaptivity protocol](../project/ADAPTIVITY_PROTOCOL.md#choosing-the-wash-rule).

*Outcome of that check:* **the rule did not pass and stays off.** With the full twin it gained under steady load and in
dust season, but lost 2.9k USD a year (−4.7k to −1.0k) under daily cycling at nominal conditions, where it washed about
six times a year instead of five. The surrogate had shown no loss there.

*Since then the rule applies at steady load only.* A unit that ran at part load for 8 h or more of the last week, by
its measured load, keeps the plain rule. This version is still off by default. On 20 fresh
plants it gained 4.0k USD a year over the old settings at steady load (+2.0k to +6.0k) and passed
[its last check](../project/ADAPTIVITY_PROTOCOL.md#the-last-round).

## Also changed

* **Filter loading** follows a depth-then-cake curve with no cap: about 20 mbar after 2,500 fired hours,
  then faster. At 35 mbar the simulator trips the unit: a filter change plus an unplanned restart (12 h
  offline). The advisor recommends a filter change at 30 mbar whatever the cost rule says.
* **Part-load losses**: the loss model prices losses at the current operating point (see above).
* **Dust season** (`DegradationRates.dust_season`): an optional period of faster fouling and filter
  loading, used by gate 5.
* **Offline duration**: a wash keeps the unit offline for the full 8 h. A sample stands for the interval
  that ends at it, and the simulator previously released the unit one sample early.

## Limits

* All economics are placeholders.
* Linearised losses (per ambient bin and load bin) are fine for the few-percent fouling levels seen here.
* Online (on-line water) washing, wash scheduling around demand, and forecasting the next recommendation
  date are not implemented.
* The filter loading curve and trip level are assumptions, not a vendor curve.
* Four seeds per environment. The base-load gains are within the seed spread. More seeds would narrow the
  intervals, at about one core-hour per run.
