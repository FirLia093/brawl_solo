"""Versioned newline-delimited envelopes with a JSON payload."""

from .data import decode, encode

WIRE_VERSION = 1
LINE_LIMIT = 65536  # Includes the line terminator.


def init_message(seat: int, info: dict) -> bytes:
    return _message(f"INIT {WIRE_VERSION} {seat}", info)


def turn_message(tick: int, observation) -> bytes:
    return _message(f"TURN {tick}", observation)


def _message(prefix: str, payload) -> bytes:
    data = f"{prefix} {encode(payload)}\n".encode("utf-8")
    if len(data) > LINE_LIMIT:
        raise ValueError("game produced an oversized protocol message")
    return data


def parse_action(line: str, tick: int):
    prefix = f"ACTION {tick} "
    if not line.startswith(prefix):
        raise ValueError("expected ACTION for the current step")
    return decode(line[len(prefix):])
