"""The debrief: the trainee's run priced against the references on the same plant.

Same seed, same events: the trainee's run, the twin's advisor (every
recommendation approved at once), doing nothing and, where the scenario asks
for it, the best single action found with hindsight. Each is scored on true
net margin over the session plus the common tail (``ScenarioRun.run_tail``).
The debrief also counts trips, refused commands, dispatcher compliance and
how long the trainee took to act after each notice, and lays out who did
what when. It is written as JSON and as a Markdown report.

Economics are the advisor's placeholders unless the scenario sets its own,
so the scores teach the reasoning, not site numbers. Every debrief says so.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from .engine import RunResult
from .references import CACHE_DIR, REFERENCE_LABELS, references

LIMITS = (
    "The plant is simulated with assumed degradation rates, and the economics are placeholders "
    "unless the scenario sets its own: the figures teach the reasoning, not site numbers. "
    "The twin's advisor is good but not optimal (gate 5); the hindsight run knows what the "
    "plant would do and no trainee can."
)
COMMAND_NAMES = {
    "offline_wash": "offline compressor wash",
    "filter_change": "inlet filter change",
    "base_load": "base load",
    "load_setpoint": "load set point",
}


def _usd(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}{abs(value):,.0f} USD"


def _signed(value: float) -> str:
    return ("+" if value >= 0 else "-") + f"{abs(value):,.0f} USD"


def response_times(notices: list[dict], actions: list[dict]) -> list[dict]:
    """For each notice, the hours until the trainee's next command (None: no command after it)."""

    out = []
    for notice in notices:
        after = [a for a in actions if a["at_h"] >= notice["at_h"] - 1e-9]
        first = min(after, key=lambda a: a["at_h"]) if after else None
        out.append(
            {
                "at_h": notice["at_h"],
                "text": notice["text"],
                "source": notice.get("source", "scenario"),
                "next_action_h": None
                if first is None
                else round(first["at_h"] - notice["at_h"], 2),
                "next_action": None if first is None else first["command"],
            }
        )
    return out


def compare(
    scenario,
    trainee: RunResult,
    refs: dict[str, RunResult],
    notices: list[dict] | None = None,
    advice: list[dict] | None = None,
    instructor_log: list[dict] | None = None,
    meta: dict | None = None,
) -> dict:
    """Build the debrief from finished runs (no simulation here)."""

    notices, advice, instructor_log = notices or [], advice or [], instructor_log or []
    runs = {"trainee": trainee, **refs}
    deltas = {name: round(trainee.total_usd - ref.total_usd, 0) for name, ref in refs.items()}
    actions = trainee.actions
    refused = [a for a in actions if not a["accepted"]]
    timeline = sorted(
        [
            {"at_h": n["at_h"], "who": n.get("source", "scenario"), "what": n["text"]}
            for n in notices
        ]
        + [
            {
                "at_h": a["at_h"],
                "who": "trainee",
                "what": (
                    f"{COMMAND_NAMES.get(a['command'], a['command'])}"
                    + (f" {a['mw']:g} MW" if a.get("mw") is not None else "")
                    + (" (accepted)" if a["accepted"] else f" (refused: {a['reason']})")
                ),
            }
            for a in actions
        ]
        + [
            {"at_h": a["at_h"], "who": "advisor (shadow)", "what": f"recommends {a['kind']}"}
            for a in advice
        ]
        + [
            {"at_h": e["at_h"], "who": "plant", "what": "filter trip"}
            for e in trainee.timeline
            if e.get("event") == "filter_trip"
        ]
        + [
            {
                "at_h": e["at_h"],
                "who": "plant",
                "what": "line trip, unit off the grid"
                if e["what"] == "trip"
                else "back on the grid after the line trip",
            }
            for e in trainee.timeline
            if e.get("event") == "grid_trip"
        ]
        + [
            {
                "at_h": e["at_h"],
                "who": f"instructor ({e['by']})",
                "what": e["action"] + (f" {e['event']}" if "event" in e else ""),
            }
            for e in instructor_log
        ],
        key=lambda row: row["at_h"],
    )
    advisor_delta = deltas.get("advisor")
    if advisor_delta is None:
        verdict = f"Your run scored {_usd(trainee.total_usd)}."
    elif abs(advisor_delta) < 500:
        verdict = "You matched the twin's advisor (within 500 USD)."
    elif advisor_delta > 0:
        verdict = f"You finished {_usd(advisor_delta)} ahead of the twin's advisor."
    else:
        verdict = f"You finished {_usd(-advisor_delta)} behind the twin's advisor."
    return {
        **(meta or {}),
        "scenario": scenario.card(),
        "verdict": verdict,
        "teaching_point": scenario.teaching_point,
        "runs": {name: run.to_dict() for name, run in runs.items()},
        "labels": {"trainee": "You", **REFERENCE_LABELS},
        "delta_usd": deltas,
        "trips": trainee.session["trips"],
        "refused": refused,
        "dispatch_met": trainee.dispatch_met,
        "responses": response_times(notices, actions),
        "advice": advice,
        "timeline": timeline,
        "tail_days": scenario.debrief.tail_days,
        "placeholder_economics": scenario.economics.placeholder,
        "limits": LIMITS,
    }


def build_debrief(session, trainee: RunResult, cache_dir: Path | None = None, workers=None) -> dict:
    """References for the session's events (rerun if the instructor moved or added one), then compare.

    A session the instructor ended early is compared with references that stop at the same
    hour. Against full-length ones, every hour not played would count as money lost.
    """

    events = None if session.standard else tuple(session.run.events)
    played, scenario = session.run.elapsed_h, session.scenario
    ended_early = not session.run.done
    refs = references(
        replace(scenario, duration_h=played) if ended_early else scenario,
        events,
        cache_dir=cache_dir or CACHE_DIR,
        workers=workers,
    )
    meta = {
        "session_id": session.session_id,
        "trainee": session.trainee,
        "asset_id": session.asset_id,
        "started_at": session.started_at,
        "standard": session.standard,
        "ended_early_h": round(played, 2) if ended_early else None,
        "injected": list(session.run.injected),
    }
    return compare(
        session.scenario,
        trainee,
        refs,
        notices=session.notices,
        advice=session.advice,
        instructor_log=session.instructor_log,
        meta=meta,
    )


def _ended_early(debrief: dict) -> list[str]:
    played = debrief.get("ended_early_h")
    if played is None:
        return []
    return [
        "",
        f"The instructor ended the session after {played:g} of {debrief['scenario']['duration_h']:g} h. "
        "Every run below stops at that hour.",
    ]


def to_markdown(debrief: dict) -> str:
    card = debrief["scenario"]
    labels = debrief["labels"]
    lines = [
        f"# Debrief: {card['title']}",
        "",
        f"Trainee: {debrief.get('trainee', 'unknown')}  ",
        f"Session: {debrief.get('session_id', '-')}"
        + (
            "" if debrief.get("standard", True) else " (non-standard: the instructor changed the events)"
        ),
        *_ended_early(debrief),
        "",
        f"**{debrief['verdict']}**",
        "",
        f"Teaching point: {debrief['teaching_point']}",
        "",
        "## Result",
        "",
        f"Net margin over the session plus a common {debrief['tail_days']:g}-day tail, "
        "on the simulator's true output and fuel.",
        "",
        "| Run | Net | You vs this run | Trips | Washes | Filter changes | Offline h |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, run in debrief["runs"].items():
        s = run["session"]
        delta = "" if name == "trainee" else _signed(debrief["delta_usd"][name])
        lines.append(
            f"| {labels.get(name, name)} | {_usd(run['total_usd'])} | {delta} | {s['trips']} "
            f"| {s['washes']} | {s['filter_changes']} | {s['offline_h']:g} |"
        )
    hindsight = debrief["runs"].get("hindsight")
    if hindsight and hindsight.get("note"):
        lines += ["", f"Hindsight: {hindsight['note']}"]
    lines += ["", "## Your decisions", ""]
    if debrief["runs"]["trainee"]["actions"]:
        for a in debrief["runs"]["trainee"]["actions"]:
            what = COMMAND_NAMES.get(a["command"], a["command"])
            mw = f" {a['mw']:g} MW" if a.get("mw") is not None else ""
            status = "accepted" if a["accepted"] else f"refused: {a['reason']}"
            lines.append(f"- {a['at_h']:g} h, {a['time']}: {what}{mw} ({status})")
    else:
        lines.append("- No commands.")
    lines += ["", "References:", ""]
    for name in ("advisor", "hindsight"):
        run = debrief["runs"].get(name)
        if run is None:
            continue
        acts = [a for a in run["actions"] if a["accepted"]]
        what = (
            ", ".join(
                f"{COMMAND_NAMES.get(a['command'], a['command'])} at {a['at_h']:g} h" for a in acts
            )
            or "no action"
        )
        lines.append(f"- {labels[name]}: {what}")
    if debrief["dispatch_met"] is not None:
        lines += ["", f"Dispatcher requests met {debrief['dispatch_met']:.0%} of the time asked."]
    if debrief["responses"]:
        lines += ["", "## Notices", ""]
        for r in debrief["responses"]:
            after = (
                "no command after it"
                if r["next_action_h"] is None
                else f"next command {r['next_action_h']:g} h later ({r['next_action']})"
            )
            lines.append(f"- {r['at_h']:g} h: {r['text']} ({after})")
    lines += ["", "## Timeline", "", "| Hour | Who | What |", "|---:|---|---|"]
    for row in debrief["timeline"]:
        lines.append(f"| {row['at_h']:g} | {row['who']} | {row['what']} |")
    lines += ["", "## Limits", "", debrief["limits"]]
    if debrief["placeholder_economics"]:
        lines.append("")
        lines.append("Economics in this scenario are the advisor's placeholders.")
    return "\n".join(lines) + "\n"


def write_debrief(debrief: dict, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "debrief.json").write_text(json.dumps(debrief, indent=1), encoding="utf-8")
    (directory / "debrief.md").write_text(to_markdown(debrief), encoding="utf-8")
    return directory
