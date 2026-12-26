# Phase 10: crew- and grid-aware wash planner

`src/turbineiq/twin/planner.py` decides *when* a due wash starts once crews and the grid limit the choice.
`src/turbineiq/plant/grid.py` gains a synthetic **grid calendar** that supplies the grid side of those limits. This
page states what both do, the assumptions, and what is checked. It serves RQ3 in the
[research roadmap](../project/RESEARCH_ROADMAP.md).

## Why a planner

The advisor's rule (see [MAINTENANCE_ADVISOR.md](MAINTENANCE_ADVISOR.md)) says *that* a wash is due. Without limits
the wash then starts at once, or, on a cycling unit, waits for the next part-load period (the low-load hold). With the
Phase 9a day crew this deadlocked: in the daily cycle the advisor held the wash for the night, the day crew could only
start it by day, and in 90 days the wash never started ([FIELD_SERVICE.md](FIELD_SERVICE.md)). The planner replaces
the hold whenever a constraint applies: it looks at every slot over the next few days, keeps the ones the crews and the
grid allow, prices them on one scale and books the cheapest.

## How a slot is priced

For a start Δ hours from now, with L the advisor's current smoothed fouling loss rate, D(s) the margin forgone while
the unit is down from slot s and C the direct cost of the wash:

```
cost(s) = L·Δ + D(s) + C
```

* **L·Δ** is the fouling loss until the slot, at today's rate.
* **D(s)** is the forecast margin over the hours of the wash, at the load and ambient expected at that hour. A part of
  the wash that falls inside a known line outage costs nothing: the unit would be off line anyway. During an
  unplanned line trip only the next 4 h are taken as free: nobody knows when such a trip will end, so the planner is
  never given its real end.
* **C** is the same for every slot; it is kept so the plan reports the full cost.

The cheapest allowed slot is booked, the earliest on a tie. Since the difference between two slots,
L·(Δ1 − Δ2) + D(s1) − D(s2), does not depend on when it is worked out, planning again at the next step keeps the same
slot unless something new is learnt (a tight day is announced, the line trips, the crew is booked).

**A first version priced slots differently, and failed.** It used the advisor's own objective, the cycle's average
cost rate (C + D(s) + I + W(Δ)) / (T + Δ), with the loss growing linearly since the last wash. In principle that is
the consistent choice: delaying a wash also starts the next cycle later, so waiting costs less than its raw fouling
loss. In practice, on development seed 101 (daily cycle, day crew, 90 days) it never washed. The likely cause (an
inference, not traced step by step): fouling approaches an asymptote, so the loss grows more slowly than the linear
assumption, the average rate keeps falling a little with each day of delay, and every new plan pushed the wash out
again. The plain
cost above has no such drift. Because it ignores that the next cycle also starts later, it charges more for waiting
than the rate rule would, so it waits less often for a cheap slot.

Slots are spaced by the harness step (4 h, at 00:00, 04:00 and so on), over a look-ahead of 96 h by default. If no
slot within the look-ahead is allowed, the planner books the first allowed one within 14 days. With the
day crew the look-ahead makes no difference (every weekday 08:00 slot is forecast to cost the same, so the earliest
wins); it matters only when a line outage is announced ahead. The protocol keeps the default.

**Forecast.** The planner forecasts load and ambient by persistence: what it measured at the same hour of the day on
its last running sample. Part load is recognised from the IGVs, as in the advisor. It reads telemetry only, never the
simulator's truth or its dispatch schedule. On the gate 5 load patterns, which repeat every day, persistence is close
to exact; on a real unit with irregular dispatch it would be the weak point and a day-ahead dispatch schedule should
replace it.

**Allowed.** A slot is allowed if a crew is free for the whole job (`CrewRoster.free_crew`, which respects shifts,
absences and earlier bookings) and the grid allows an outage (`GridCalendar.outage_allowed`), counting only the grid
windows announced by now. The planner plans again at every step until the wash starts, so a newly announced tight day
or an unplanned line trip changes the plan.

## Grid calendar (synthetic)

`plant.grid.grid_calendar(name, seed, start, days)` draws a calendar from its own random stream (seed, 4), so drawing
it moves no other random number in the plant. The simulator applies it when `PlantSimulator(grid_calendar=...)` is
set: the line opens during line outages (the existing `grid_trip` status, with its 2 h restart), and a wash or filter
change is refused on a no-outage day unless the line is out at that moment. The restart after a trip does not count. All values are assumptions chosen
to make the constraint bite, not any grid operator's rules:

| Window | `tight_grid` profile | Known ahead |
|---|---|---|
| Planned line outage | 2 a year, weekdays, 08:00 to 20:00 | 14 days |
| No-outage (tight) day | Each day with probability 0.25 in June to August, 0.05 otherwise | 24 h |
| Unplanned line trip | 2 a year, any hour, 4 to 12 h | not known |

## Gate 5

```
python -m turbineiq.validation.gate5 --crews day_crew --grid tight_grid --site docs/validation/gate5-site/site.json
```

With `--crews` (other than `unlimited`) or `--grid`, the twin plans its washes; `--planner on` or `off` forces the
choice. Calendar policies never plan: a calendar wash refused by the crew or the grid is asked for again at the next
step, which moves it to the next allowed slot. Filter changes are not planned: they follow the advisor or the site
limit as before and retry when refused. Results add `grid`, `planner`, `grid_refusals` and `washes_in_line_outage`.

## Unchanged without constraints

Without `--crews` and `--grid` the planner is off and the advisor keeps its low-load hold, so every gate 5 number is
as before. `tests/test_planner.py` checks that an empty grid calendar leaves the simulator's telemetry and truth
identical step by step, and that gate 5 only turns the planner on under a constraint.

## Restart at coarse steps

With the 4 h step of gate 5, the 2 h restart after a line outage ends inside a step. That sample is `running` with an
`online_fraction` of 0.5, and gate 5 counts margin, fuel and offline hours by it. The step in which an unplanned trip
begins is still counted as fully offline, up to 4 h too much per trip and the same for every policy.

## Changes to gate 5 numbers (22 Dec 2026)

Rerunning gate 5 **with a grid calendar** (`--grid tight_grid`) gives different numbers from before, for the twin and
the calendars:

* the restart after a line outage now counts as hours offline (see above), which lowers every policy's margin;
* the planner no longer knows when an unplanned trip will end, and a trip that is over no longer lifts a no-outage day;
* a filter change the twin was refused is asked for again while the unit is off line, as the calendars always did.

Without a grid calendar nothing changes, with or without crews: all three act only around a line outage. Checked on the
surrogate model with development seeds 101 to 108, twin and 30-day calendar, three load patterns: 96 of 96 runs
identical without a grid calendar; with it, margins fell by 2,700 to 7,600 USD a year.

## Limits

* **Slot grid.** Starts only on the 4 h harness steps. With the day crew (07:00 to 19:00) and an 8 h wash, the only
  start is 08:00, as in Phase 9a. A finer step would add 07:00 to 11:00 starts.
* **Flat loss rate.** L·Δ holds today's loss rate over the wait. Fouling is still growing at that point, so this
  slightly understates the cost of waiting; over a 96 h look-ahead the difference is small.
* **One job at a time.** The planner books washes only. A filter change and a wash are not combined into one outage,
  and the planner does not reserve the crew ahead of time (it checks availability at each step).
* **Grid and crew signals are synthetic**, as in Phases 8a and 9a.

## First look (one development seed, 90 days, not a result)

Seed 101, daily cycle, UCI 551 site profile, 90 days. Development seed and too short to carry any claim:

| Run | Washes (day) | Net margin |
|---|---|---|
| Twin, no constraints (main, low-load hold) | 64 | not rerun here |
| Twin, day crew, no planner (Phase 9a) | none in 90 days | see FIELD_SERVICE.md |
| Twin, day crew, planner | 68 | 1,320,358 USD |
| Twin, day crew and `tight_grid`, planner | 68 (a 90-day calendar draws no line outage at all) | 1,320,358 USD |
| 30-day calendar, day crew and `tight_grid` | 32, 62 (waits 56 h and 0 h) | 1,310,465 USD |

The deadlock is gone: the wash starts at the first weekday 08:00 slot. Whether planning pays over a year is for the
protocol's tuning and test runs.
