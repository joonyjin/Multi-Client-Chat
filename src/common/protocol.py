"""Message parsing, validation, and encoding for the chat protocol (docs/protocol.md)."""

import json
import re

MAX_MESSAGE_SIZE = 8192
MAX_TEXT_LENGTH = 1000

_NICK_RE = re.compile(r"[A-Za-z0-9]{3,16}")
_ROOM_RE = re.compile(r"[a-z0-9-]{1,32}")


class ProtocolError(Exception):
    """A protocol violation. `fatal` errors close the connection."""

    def __init__(self, code: str, message: str, fatal: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fatal = fatal


def too_large_error() -> ProtocolError:
    return ProtocolError(
        "MESSAGE_TOO_LARGE", f"message exceeds {MAX_MESSAGE_SIZE} bytes", fatal=True
    )


def _valid_nick(value) -> bool:
    return isinstance(value, str) and _NICK_RE.fullmatch(value) is not None


def _valid_room(value) -> bool:
    return isinstance(value, str) and _ROOM_RE.fullmatch(value) is not None


def _valid_text(value) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= MAX_TEXT_LENGTH


# Client-to-server message types and the fields each one requires.
_CLIENT_MESSAGES = {
    "login": {"nick": _valid_nick},
    "join": {"room": _valid_room},
    "leave": {"room": _valid_room},
    "msg": {"room": _valid_room, "text": _valid_text},
    "quit": {},
}


def decode_line(line: bytes) -> dict:
    """Parse and validate one client line. Raises ProtocolError on any violation."""
    if len(line) > MAX_MESSAGE_SIZE:
        raise too_large_error()
    try:
        obj = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProtocolError("INVALID_JSON", "line is not valid JSON", fatal=True) from None

    if not isinstance(obj, dict):
        raise ProtocolError("INVALID_JSON", "message must be a JSON object", fatal=True)

    msg_type = obj.get("type")
    if not isinstance(msg_type, str) or msg_type not in _CLIENT_MESSAGES:
        raise ProtocolError("UNKNOWN_TYPE", "missing or unsupported message type")

    for field, is_valid in _CLIENT_MESSAGES[msg_type].items():
        if field not in obj or not is_valid(obj[field]):
            raise ProtocolError("INVALID_FIELD", f"invalid or missing field: {field}")
    return obj


def encode(message: dict) -> bytes:
    """Encode a message as one compact JSON line. Keeps non-ASCII characters unescaped."""
    text = json.dumps(message, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8") + b"\n"
