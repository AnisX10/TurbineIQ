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
4. **Learning.** Twelve hours after a wash, the advisor compares the
   recovery it predicted with the recovery it observed, and updates its wash
   effectiveness (starting at 0.9, with a 50 % learning rate). Whatever the
   wash did not recover becomes the new reference, so the next cycle counts
   only new fouling.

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

One simulated year at base load, with telemetry every 4 h and the nominal
degradation rates:

* The twin starts with a 48 h baseline, and its recommendations are approved
  at once by the test harness.
* `calendar_30d` washes every 30 days and changes the filter at a 20 mbar
  alarm. It is the reference, chosen before the run.
* Net margin is computed from the simulator's *true* output and fuel, minus
  the direct cost of each action. Margin lost while the unit is offline
  counts.

**Constant fouling all year**

| Policy | Net margin (USD) | vs calendar_30d | Energy (MWh) | Washes | Filter changes | Offline (h) |
|---|---|---|---|---|---|---|
| **twin** | 6,001,752 | **+20,881** | 345,469 | 7 | 3 | 68 |
| calendar_15d | 5,814,757 | −166,114 | 345,251 | 24 | 3 | 204 |
| calendar_30d | 5,980,871 | 0 | 346,485 | 12 | 3 | 108 |
| calendar_60d | 5,988,511 | +7,640 | 344,714 | 6 | 3 | 60 |
| calendar_90d | 5,955,725 | −25,146 | 343,009 | 4 | 3 | 44 |

**Spring dust season (days 60 to 150, fouling and filter loading three times faster)**

| Policy | Net margin (USD) | vs calendar_30d | Energy (MWh) | Washes | Filter changes | Offline (h) |
|---|---|---|---|---|---|---|
| **twin** | 5,871,711 | **+28,257** | 340,029 | 7 | 2 | 64 |
| calendar_15d | 5,688,568 | −154,886 | 343,653 | 24 | 5 | 212 |
| calendar_30d | 5,843,454 | 0 | 344,529 | 12 | 5 | 116 |
| calendar_60d | 5,840,346 | −3,108 | 342,423 | 6 | 5 | 68 |
| calendar_90d | 5,822,135 | −21,319 | 341,174 | 4 | 5 | 52 |

**Result: pass in both environments.** Read it with care:

* **The gain is small.** It is about 0.35 % to 0.5 % of a year's margin,
  from a single seed. With steady fouling, a fixed calendar that happens to
  have the right interval (60 days here) gets close to the twin. The twin's
  edge is that it does not need to know the interval in advance.
* **Washes.** The twin washed 7 times a year in both environments. With a
  dust season, it washed sooner during the dusty months (day 80 and 124)
  and less often outside them.
* **Filter (dust season).** Much of the twin's gain comes from changing the
  filter twice instead of five times, running it dirtier for longer. The
  simulator caps filter ΔP at 25 mbar, which makes running dirty look cheaper
  than it may be. That part of the gain is not trustworthy until the filter
  model has a realistic loading curve without a cap.
* **Wash effectiveness.** The twin learned 0.97 and 0.95, relative to the
  fouling since the last wash (it started from 0.9).
* **Same economics.** The calendar policies use the same placeholder
  economics. Real prices could change which policy wins.

Reproduce with `python -m turbineiq.validation.gate5`. The 10 runs go in
parallel and take about an hour on 4 cores.

## Also changed

* **Dust season** (`DegradationRates.dust_season`): an optional period of
  faster fouling and filter loading, used by gate 5.
* **Offline duration**: a wash now keeps the unit offline for the full 8 h.
  A sample stands for the interval that ends at it, and the simulator
  previously released the unit one sample early.

## Limits

* All economics are placeholders.
* Base load only. At part load, fouling costs fuel rather than output,
  which the loss model does not yet cover.
* Linearised losses (per ambient bin) are fine for the few-percent fouling
  levels seen here.
* Online (on-line water) washing, wash scheduling around demand, and
  forecasting of the next recommendation date are not implemented.
* The simulator's wash removes 85 % of fouling. The advisor starts from
  0.9 and has to learn the true value.
* The filter ΔP cap in the simulator (25 mbar) flatters any policy that
  runs the filter dirty.
* The gate uses a single seed. The margins are small enough that seed
  spread matters; running more seeds is a cheap next step.
