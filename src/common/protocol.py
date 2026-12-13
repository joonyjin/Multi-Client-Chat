"""Message parsing, validation, and encoding for the chat protocol (docs/protocol.md)."""

import json
import re

MAX_MESSAGE_SIZE = 8192
MAX_TEXT_LENGTH = 1000

_NICK_RE = re.compile(r"[A-Za-z0-9]{3,16}")
_ROOM_RE = re.compile(r"[a-z0-9-]{1,32}")

_REFS = ("login", "join", "leave", "msg")
_EVENT_KINDS = ("join", "leave")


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


# --- field validators: each takes any value and returns True if it is acceptable ---


def _valid_nick(value) -> bool:
    return isinstance(value, str) and _NICK_RE.fullmatch(value) is not None


def _valid_room(value) -> bool:
    return isinstance(value, str) and _ROOM_RE.fullmatch(value) is not None


def _valid_text(value) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= MAX_TEXT_LENGTH


def _valid_str(value) -> bool:
    return isinstance(value, str) and value != ""


def _valid_ref(value) -> bool:
    return isinstance(value, str) and value in _REFS


def _valid_kind(value) -> bool:
    return isinstance(value, str) and value in _EVENT_KINDS


def _valid_timestamp(value) -> bool:
    # bool is a subclass of int in Python, so True would pass isinstance(value, int)
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


# --- message tables: message type -> required fields and their validators ---

_CLIENT_MESSAGES = {
    "login": {"nick": _valid_nick},
    "join": {"room": _valid_room},
    "leave": {"room": _valid_room},
    "msg": {"room": _valid_room, "text": _valid_text},
    "quit": {},
}

_SERVER_MESSAGES = {
    "ok": {"ref": _valid_ref},
    "error": {"code": _valid_str, "message": _valid_str},
    "msg": {
        "room": _valid_room,
        "from": _valid_nick,
        "text": _valid_text,
        "ts": _valid_timestamp,
    },
    "event": {"kind": _valid_kind, "room": _valid_room, "nick": _valid_nick},
}


def _decode(line: bytes, messages: dict) -> dict:
    """Parse one line and validate it against a message table."""
    if len(line) > MAX_MESSAGE_SIZE:
        raise too_large_error()

    try:
        obj = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProtocolError("INVALID_JSON", "line is not valid JSON", fatal=True) from None

    if not isinstance(obj, dict):
        raise ProtocolError("INVALID_JSON", "message must be a JSON object", fatal=True)

    msg_type = obj.get("type")
    if not isinstance(msg_type, str) or msg_type not in messages:
        raise ProtocolError("UNKNOWN_TYPE", "missing or unsupported message type")

    for field, is_valid in messages[msg_type].items():
        if field not in obj or not is_valid(obj[field]):
            raise ProtocolError("INVALID_FIELD", f"invalid or missing field: {field}")

    return obj


def decode_line(line: bytes) -> dict:
    """Decode and validate one client-to-server line. Raises ProtocolError."""
    return _decode(line, _CLIENT_MESSAGES)


def decode_server_line(line: bytes) -> dict:
    """Decode and validate one server-to-client line. Raises ProtocolError."""
    return _decode(line, _SERVER_MESSAGES)


def encode(message: dict) -> bytes:
    """Encode a message as one compact JSON line. Keeps non-ASCII characters unescaped."""
    text = json.dumps(message, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8") + b"\n"
