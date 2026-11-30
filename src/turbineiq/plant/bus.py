"""Message contract between the plant simulator and the twin (MQTT, JSON).

Topics, per asset:

* ``turbineiq/<asset>/telemetry``     plant -> twin, sensor readings only
* ``turbineiq/<asset>/commands``      twin  -> plant, allowlisted commands
* ``turbineiq/<asset>/commands/ack``  plant -> twin, accepted or refused

The validators are strict on purpose: a telemetry message with any field or
tag outside the contract is rejected, so hidden truth cannot leak into the
twin by accident.
"""

from __future__ import annotations

import json
import math
from datetime import datetime

from .sensors import TAGS
from .simulator import COMMANDS

TOPIC_ROOT = "turbineiq"
TELEMETRY_FIELDS = frozenset({"time", "asset_id", "seq", "status", "tags"})
COMMAND_FIELDS = frozenset({"command", "mw", "request_id"})


class ContractError(ValueError):
    """A message does not match the plant/twin contract."""


def telemetry_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/telemetry"


def command_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/commands"


def ack_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/commands/ack"


def validate_telemetry(message: dict) -> dict:
    if not isinstance(message, dict):
        raise ContractError("telemetry must be a JSON object")
    fields = set(message)
    if fields != TELEMETRY_FIELDS:
        raise ContractError(
            f"telemetry fields must be {sorted(TELEMETRY_FIELDS)}; got {sorted(fields)}"
        )
    try:
        stamp = datetime.fromisoformat(message["time"])
    except (TypeError, ValueError) as exc:
        raise ContractError("time must be an ISO 8601 string") from exc
    if stamp.tzinfo is None:
        raise ContractError("time must carry a timezone")
    if not isinstance(message["asset_id"], str) or not message["asset_id"]:
        raise ContractError("asset_id must be a non-empty string")
    if isinstance(message["seq"], bool) or not isinstance(message["seq"], int):
        raise ContractError("seq must be an integer")
    if not isinstance(message["status"], str):
        raise ContractError("status must be a string")
    tags = message["tags"]
    if not isinstance(tags, dict):
        raise ContractError("tags must be an object")
    unknown = set(tags) - set(TAGS)
    if unknown:
        raise ContractError(f"tags outside the sensor list: {sorted(unknown)}")
    for tag, value in tags.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ContractError(f"tag {tag} must be a number")
        if not math.isfinite(value):
            raise ContractError(f"tag {tag} must be finite")
    return message


def encode_telemetry(message: dict) -> bytes:
    return json.dumps(validate_telemetry(message), separators=(",", ":")).encode()


def decode_telemetry(payload: bytes) -> dict:
    try:
        message = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError("telemetry is not valid JSON") from exc
    return validate_telemetry(message)


def decode_command(payload: bytes) -> dict:
    """Parse a command. Only shape is checked here; the simulator decides."""

    try:
        message = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError("command is not valid JSON") from exc
    if not isinstance(message, dict):
        raise ContractError("command must be a JSON object")
    if set(message) - COMMAND_FIELDS:
        raise ContractError(f"command fields must be within {sorted(COMMAND_FIELDS)}")
    if message.get("command") not in COMMANDS:
        raise ContractError(f"unknown command {message.get('command')!r}")
    return message


def encode_command(
    command: str, *, mw: float | None = None, request_id: str | None = None
) -> bytes:
    message: dict = {"command": command}
    if mw is not None:
        message["mw"] = mw
    if request_id is not None:
        message["request_id"] = request_id
    payload = json.dumps(message).encode()
    decode_command(payload)
    return payload
