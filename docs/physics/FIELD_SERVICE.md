# Phase 9a: crew availability and maintenance log (synthetic)

`src/turbineiq/plant/field_service.py` adds the two things the wash-planning study needs from field service
([research roadmap](../project/RESEARCH_ROADMAP.md), RQ3): a crew roster that says when an offline wash or filter
change can start, and a log of every job with readings before and after it. It is deliberately thin: there is no work
order board, crew calendar page or Unity view (Phases 9b and 9c). Shift times, absence rates and crew names are
assumptions, not taken from any operator or service company, and every log entry carries `"synthetic": true`.

Phase 9b adds a work order board, a crew calendar and a log page for the live twin on top of this:
see [work orders](WORK_ORDERS.md). Studies use only what is on this page.

## Crews

| Part | Rule | Values (assumed) |
|---|---|---|
| Shift | A crew works a daily window on set weekdays. A night shift may cross midnight | Day crew 07:00 to 19:00, Monday to Friday |
| Fit | A job must start and finish inside one shift. An 8 h wash can start 07:00 to 11:00; a 4 h filter change 07:00 to 15:00 | Wash 8 h, filter change 4 h (as in the simulator) |
| Absence | A crew is away for a whole shift with a fixed chance per day (leave, training, another unit's job) | `day_crew` 10 %, `shared_crew` 50 %, `day_and_night_crew` 10 % each |
| Booking | A crew does one job at a time | |
| Trip | A filter change after a high-ΔP protection trip does not wait for the roster. It is logged as a call-out | |

Rosters: `unlimited` (always free), `day_crew`, `shared_crew`, and `day_and_night_crew` (the day crew plus a night crew, 19:00 to 07:00 on weeknights, for the Phase 10 night-crew sensitivity) (`ROSTERS` in the module). Absences come from a random
stream of the roster's own, drawn per crew and per day, so asking in a different order gives the same answer and no
other random stream in the plant moves.

`PlantSimulator(crews=...)` refuses a wash or filter change when no crew is free and says when the next one is
(`no crew free for 8 h (next 2026-02-02T07:00:00+00:00)`). `CrewRoster.next_start()` gives that slot to a planner
(Phase 10). With `crews=None`, the default, nothing changes.

## Maintenance log

The simulator writes one `LogEntry` per wash or filter change to `sim.maintenance_log`:

| Field | Meaning |
|---|---|
| `kind`, `cause` | `offline_wash` or `filter_change`; `planned` or `trip` |
| `requested_at` | The first refused request for this kind since the last job of the kind (equal to `started_at` if it started at once) |
| `started_at`, `finished_at` | Work start, and the first sample back on line |
| `waited_h` | `started_at - requested_at` |
| `crew`, `work_order` | Who did it (`unlimited` without a roster, `call-out` after a trip), and the command's `request_id` |
| `before`, `after` | Measured readings (`AMB_T`, `DWATT`, `FUEL_FLOW`, `CPD`, `CTD`, `TTXM`, `IGV`, `FILTER_DP`, heat rate) from the last sample before the work and the first sample after it |
| `effectiveness` | Share of the recoverable fouling the advisor saw the wash remove, once settled (gate 5 fills it in) |

The before and after readings are raw: a wash that ends in the cool of the evening looks better than it is. The
advisor's health estimate is the ambient-corrected measure; the log keeps the raw readings for the record.

`MaintenanceLog.save()` and `load()` write and read JSON lines. `MaintenanceAdvisor.load_history(entries)` starts an
advisor from a log: the last wash and filter change set where its loss bookkeeping begins, and the logged wash
effectiveness values are learned again in order. `WorkOrder.from_recommendation()` turns advice into a draft order
(draft, approved, in progress, done or cancelled); only an approved order gives a plant command, with its id as
`request_id`.

## Gate 5 with crews

```
python -m turbineiq.validation.gate5 --crews day_crew --out data/generated/gate5-day-crew
```

A refused job is asked for again at the next 4 h step. A calendar wash that falls on a blocked slot therefore moves to
the next free one, and a twin recommendation waits in the same way. The results add `crew_refusals`,
`mean_wash_wait_h` and `max_wash_wait_h`. Since the 4 h steps land on 00:00, 04:00, 08:00 and so on, the only start
the day crew can take for a wash is 08:00. Phase 10 will plan into the allowed slots rather than retry.

## Unchanged without crews

Without a roster, and with `unlimited`, every gate 5 number is the same as before. Checked on 90-day runs of seed 101,
twin and 30-day calendar in all three environments, against the Phase 8a branch: `net_margin_usd`, energy, fuel,
washes, filter changes, trips, offline hours and wash days are identical. `tests/test_field_service.py` checks that
the simulator's telemetry and truth are identical step by step with an unlimited roster.

## First look with the day crew (one seed, 90 days, not a result)

A single 90-day run of seed 101 with `--crews day_crew`, only to see that the constraint bites. It is a development
seed and too short to carry any claim:

| Policy, environment | Washes on day (no roster → day crew) | Wash waits | Net margin change |
|---|---|---|---|
| 30-day calendar, all three | 30, 60 → 32, 62 (day 30 is a Saturday) | 56 h and 0 h | −4.8k to +1.2k USD |
| Twin, constant and dust season | 46 → 50 | 84 h | +0.4k to +0.5k USD |
| Twin, daily cycle | 64 → **none** | still waiting at day 90 | +8.1k USD (no wash done yet, so no cost booked) |

The daily-cycle case shows a real conflict, left for Phase 10 to solve: the advisor holds a due wash for the night-time
part-load period (the low-load hold), but the day crew only works by day. At night the wash is refused for want of a
crew; by day the advisor holds it again for low load. The wash never starts. A planner that looks at
`CrewRoster.next_start()` and weighs the part-load saving against the crew's hours has to break this tie.

Phase 10 does this: see [WASH_PLANNER.md](WASH_PLANNER.md). Under a crew roster the twin no longer holds the wash for
low load; the planner prices each allowed slot, including the load at that hour, and books the cheapest.
