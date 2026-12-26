# Phase 9b: work orders, crew calendar and wash log (synthetic)

The live twin's advice becomes a job that people plan, staff and approve. `src/turbineiq/plant/work_orders.py` holds
the board, `src/turbineiq/api/work_orders.py` its routes, and the web app shows it under **Work orders**. It builds on
the crews and maintenance log of [Phase 9a](FIELD_SERVICE.md). Crews, shifts and absences are made up, and commands
reach the plant simulator only.

## States

| State | Means | Moves on when |
|---|---|---|
| `draft` | The advisor recommended a wash or filter change, or a person asked for one | A person plans it |
| `planned` | It has a start time that at least one crew can work | A person assigns a crew |
| `assigned` | It has a crew that is free for the whole job | A person approves it, then its slot arrives |
| `in_progress` | The simulator accepted the command | The first sample after the work has ended |
| `done` | The work is over and the crew is free. The unit can still be down if the line is out; the log says when it was back on line | |
| `cancelled` | Cancelled by a person, or no longer needed. `reason` says which | |

`approve` also works on a draft or a planned job and fills in the next free slot and crew.

**Approval is for a slot.** An approved job stays `assigned` with `approved: true`, and the API sends the command at
the first sample at or after the planned start. A person does not press a button at that moment, because at the usual
900x a 12 h shift lasts 48 seconds. Changing the slot or the crew withdraws the approval. If a slot passes by more than
an hour without the command going out, the job returns to draft and needs a new approval. A late approval is refused
when the work no longer fits the crew's shift.

## Rules

- One open job per kind. The unit can only be down for one job at a time, whichever crew does it.
- A job must fit inside one shift (wash 8 h, filter change 4 h). Two crews work Monday to Friday, Crew A 07:00 to
  19:00 and Crew B 19:00 to 07:00, each away for a whole shift with a 10 % chance per day.
- A job from a recommendation is sent by approving that recommendation, so the database keeps the decision and the
  command together. Cancelling it rejects the recommendation.
- A wash or filter change started from the live page is logged too, and cancels the open job of its kind. So does a
  filter change after a high-ΔP trip.
- If the simulator refuses, or does not answer within a simulated hour, the job keeps its slot and says why. It needs
  approval again.

## Routes

Each POST body has `decided_by`. Times are simulated ISO 8601 with a zone. A refused step is a 409 with the reason.

| Method | Path | Body, besides `decided_by` |
|---|---|---|
| GET | `/api/live/work-orders` | Orders, crews, 14-day calendar and log |
| POST | `/api/live/work-orders` | `kind`: `offline_wash` or `filter_change` |
| POST | `/api/live/work-orders/{id}/plan` | Optional `start` (default: next free slot) and `crew` |
| POST | `/api/live/work-orders/{id}/assign` | `crew` |
| POST | `/api/live/work-orders/{id}/approve` | |
| POST | `/api/live/work-orders/{id}/cancel` | Optional `reason` |

The live snapshot has `work_orders` and `crews`, and `/api/live/stream` sends `work_order` (one full order) and `crews`
when they change.

## Limits

- **The calendar binds the board only.** The live simulator runs without a roster, so the direct wash and filter
  commands still work at any hour. Only the simulator inside a study enforces a roster.
- **The slot is the next free one, not the best one.** The board does not use the
  [wash planner](WASH_PLANNER.md), prices or the grid calendar.
- **The log's readings are raw**, taken just before and just after a job. Ambient temperature moves them as well.
- **Storage is one JSON file per asset** in `data/generated/work_orders/` (or `TURBINEIQ_WORK_ORDER_DIR`), so one API
  process should own an asset. The log misses jobs that ran while the API was off.
- When the simulator is restarted, whatever start time it is given, open jobs are cancelled. The finished log is kept.
