"""Recommendations: store, review, and approve. A person always decides.

    python -m turbineiq.twin.recommendations list
    python -m turbineiq.twin.recommendations approve 12 --by "Anis"
    python -m turbineiq.twin.recommendations reject 12 --by "Anis"

Approving publishes the command to the plant *simulator's* command topic with
``request_id = "rec-<id>"``. When the simulator accepts it, ingest writes the
command to ``command_log`` linked to the recommendation. There is no path
from here to a real control system: the topic belongs to the simulator, and
``command_log.target`` can only be ``simulator``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timezone

from turbineiq.plant.bus import TOPIC_ROOT, command_topic, encode_command
from turbineiq.plant.simulator import ASSET_ID

from .advisor import Recommendation

_REQUEST_ID = re.compile(r"^rec-(\d+)$")


def recommendations_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/recommendations"


def decisions_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/decisions"


def recommendation_id(request_id: object) -> int | None:
    """The recommendation behind a command's request_id, if any."""

    match = _REQUEST_ID.match(request_id) if isinstance(request_id, str) else None
    return int(match.group(1)) if match else None


def insert(connection, asset_id: str, rec: Recommendation) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO recommendation (created_at, asset_id, kind, payload, justification) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (rec.time, asset_id, rec.kind, json.dumps(rec.payload()), rec.justification),
        )
        rec_id = cursor.fetchone()[0]
    connection.commit()
    return int(rec_id)


def list_open(connection, asset_id: str) -> list[tuple]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, created_at, kind, justification FROM recommendation "
            "WHERE asset_id = %s AND status = 'open' ORDER BY id",
            (asset_id,),
        )
        return list(cursor.fetchall())


def expire_open(
    connection,
    asset_id: str,
    after: datetime | None = None,
    done: tuple[str, datetime] | None = None,
) -> list[tuple[int, str]]:
    """Close open recommendations that no longer apply. Returns their (id, kind).

    They are dated in simulated time: with ``after``, only those dated later than it, which
    a run that has only reached ``after`` cannot have raised. With ``done`` (a kind of work and
    when it was done), only those of that kind made up to then.
    """

    kind, until = done or (None, None)

    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE recommendation SET status = 'expired' "
            "WHERE asset_id = %s AND status = 'open' "
            "AND (%s::timestamptz IS NULL OR created_at > %s::timestamptz) "
            "AND (%s::text IS NULL OR (kind = %s::text AND created_at <= %s::timestamptz)) "
            "RETURNING id, kind",
            (asset_id, after, after, kind, kind, until),
        )
        rows = [(int(rec_id), kind) for rec_id, kind in cursor.fetchall()]
    connection.commit()
    return rows


def decide(
    connection, rec_id: int, approved: bool, decided_by: str, asset_id: str | None = None
) -> dict:
    """Record a person's decision; returns the recommendation's kind and payload.

    With ``asset_id``, a recommendation for another asset is refused and left as it was.
    """

    if not decided_by.strip():
        raise ValueError("a decision needs the name of the person deciding")
    status = "approved" if approved else "rejected"
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE recommendation SET status = %s, decided_by = %s, decided_at = %s "
            "WHERE id = %s AND status = 'open' AND (%s::text IS NULL OR asset_id = %s::text) "
            "RETURNING asset_id, kind, payload",
            (status, decided_by.strip(), datetime.now(timezone.utc), rec_id, asset_id, asset_id),
        )
        row = cursor.fetchone()
    if row is None:
        connection.rollback()
        where = f" for {asset_id}" if asset_id else ""
        raise ValueError(f"recommendation {rec_id} is not open{where}")
    connection.commit()
    asset_id, kind, payload = row
    if isinstance(payload, str):
        payload = json.loads(payload)
    return {"id": rec_id, "asset_id": asset_id, "kind": kind, "payload": payload}


def command_for(decision: dict) -> bytes:
    """The simulator command for an approved recommendation."""

    command = decision["payload"]["command"]
    return encode_command(
        command["command"], mw=command.get("mw"), request_id=f"rec-{decision['id']}"
    )


def main(argv: list[str] | None = None) -> None:
    import paho.mqtt.client as mqtt
    import psycopg

    from .ingest import database_dsn

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("list", "approve", "reject"))
    parser.add_argument("id", type=int, nargs="?")
    parser.add_argument("--by", default="")
    parser.add_argument("--asset", default=ASSET_ID)
    parser.add_argument("--host", default=os.environ.get("TURBINEIQ_MQTT_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883))
    )
    args = parser.parse_args(argv)

    with psycopg.connect(database_dsn()) as connection:
        if args.action == "list":
            for rec_id, created, kind, justification in list_open(connection, args.asset):
                print(f"#{rec_id} {created:%Y-%m-%d %H:%M} {kind}\n    {justification}")
            return
        if args.id is None:
            parser.error("an id is needed")
        # The bus first: a decision that is recorded but never sent could not be made again.
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="turbineiq-approver")
        client.connect(args.host, args.port, keepalive=30)
        decision = decide(connection, args.id, args.action == "approve", args.by)

    client.loop_start()
    if args.action == "approve":
        client.publish(
            command_topic(decision["asset_id"]), command_for(decision), qos=1
        ).wait_for_publish(10)
    client.publish(
        decisions_topic(decision["asset_id"]),
        json.dumps({"id": args.id, "kind": decision["kind"], "approved": args.action == "approve"}),
        qos=1,
    ).wait_for_publish(10)
    client.loop_stop()
    client.disconnect()
    print(f"recommendation #{args.id} {args.action}d by {args.by}")


if __name__ == "__main__":
    main()
