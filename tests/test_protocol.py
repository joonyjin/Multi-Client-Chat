import json

import pytest

from common.protocol import (
    MAX_MESSAGE_SIZE,
    ProtocolError,
    decode_line,
    decode_server_line,
    encode,
    too_large_error,
)


def line(obj) -> bytes:
    return json.dumps(obj).encode("utf-8") + b"\n"


def test_decode_login():
    assert decode_line(line({"type": "login", "nick": "alice"})) == {
        "type": "login",
        "nick": "alice",
    }


def test_decode_quit_needs_no_fields():
    assert decode_line(line({"type": "quit"})) == {"type": "quit"}


@pytest.mark.parametrize("raw", [b"not json\n", b"[1, 2]\n", b'"text"\n', b"\xff\xfe\n"])
def test_invalid_json_is_fatal(raw):
    with pytest.raises(ProtocolError) as exc:
        decode_line(raw)
    assert exc.value.code == "INVALID_JSON"
    assert exc.value.fatal is True


@pytest.mark.parametrize("obj", [{}, {"type": "dance"}, {"type": 5}, {"type": ["login"]}])
def test_unknown_type(obj):
    with pytest.raises(ProtocolError) as exc:
        decode_line(line(obj))
    assert exc.value.code == "UNKNOWN_TYPE"
    assert exc.value.fatal is False


@pytest.mark.parametrize("nick", ["abc", "a" * 16, "Alice99"])
def test_valid_nicks(nick):
    assert decode_line(line({"type": "login", "nick": nick}))["nick"] == nick


@pytest.mark.parametrize("room", ["a", "a" * 32, "my-room-1"])
def test_valid_rooms(room):
    assert decode_line(line({"type": "join", "room": room}))["room"] == room


def test_text_limits_count_characters_not_bytes():
    ok = decode_line(line({"type": "msg", "room": "r", "text": "안" * 1000}))
    assert len(ok["text"]) == 1000


@pytest.mark.parametrize(
    "obj",
    [
        {"type": "login"},
        {"type": "login", "nick": "ab"},
        {"type": "login", "nick": "a" * 17},
        {"type": "login", "nick": "bad nick!"},
        {"type": "login", "nick": 123},
        {"type": "join", "room": "General"},
        {"type": "join", "room": ""},
        {"type": "join", "room": "a" * 33},
        {"type": "leave"},
        {"type": "msg", "room": "general"},
        {"type": "msg", "room": "general", "text": ""},
        {"type": "msg", "room": "general", "text": "x" * 1001},
        {"type": "msg", "text": "hello"},
    ],
)
def test_invalid_fields(obj):
    with pytest.raises(ProtocolError) as exc:
        decode_line(line(obj))
    assert exc.value.code == "INVALID_FIELD"
    assert exc.value.fatal is False


def test_too_large_is_fatal():
    with pytest.raises(ProtocolError) as exc:
        decode_line(b"x" * MAX_MESSAGE_SIZE + b"\n")
    assert exc.value.code == "MESSAGE_TOO_LARGE"
    assert exc.value.fatal is True


def test_encode_is_compact_single_line():
    assert encode({"type": "ok", "ref": "login"}) == b'{"type":"ok","ref":"login"}\n'


def test_encode_keeps_non_ascii_unescaped():
    assert "안녕".encode("utf-8") in encode({"type": "msg", "text": "안녕"})


def test_worst_case_message_fits_size_limit():
    worst = {
        "type": "msg",
        "room": "r" * 32,
        "from": "n" * 16,
        "text": "😀" * 1000,
        "ts": 1764201600,
    }
    assert len(encode(worst)) <= MAX_MESSAGE_SIZE


def test_too_large_error_is_fatal():
    err = too_large_error()
    assert err.code == "MESSAGE_TOO_LARGE"
    assert err.fatal is True
    assert str(MAX_MESSAGE_SIZE) in err.message


# --- server-to-client messages ---


@pytest.mark.parametrize(
    "message",
    [
        {"type": "ok", "ref": "login"},
        {"type": "ok", "ref": "msg"},
        {"type": "error", "code": "NICK_TAKEN", "message": "nickname already in use"},
        {"type": "msg", "room": "general", "from": "alice", "text": "hello", "ts": 1764201600},
        {"type": "event", "kind": "join", "room": "general", "nick": "bob"},
        {"type": "event", "kind": "leave", "room": "general", "nick": "bob"},
    ],
)
def test_decode_server_messages(message):
    assert decode_server_line(encode(message)) == message


@pytest.mark.parametrize(
    "obj",
    [
        {"type": "ok"},
        {"type": "ok", "ref": "dance"},
        {"type": "error", "code": "NICK_TAKEN"},
        {"type": "error", "message": "something"},
        {"type": "msg", "room": "general", "from": "alice", "text": "hi"},
        {"type": "msg", "room": "general", "from": "alice", "text": "hi", "ts": "now"},
        {"type": "msg", "room": "general", "from": "alice", "text": "hi", "ts": True},
        {"type": "msg", "room": "General", "from": "alice", "text": "hi", "ts": 1},
        {"type": "event", "kind": "kick", "room": "general", "nick": "bob"},
        {"type": "event", "kind": "join", "room": "general"},
    ],
)
def test_invalid_server_message_fields(obj):
    with pytest.raises(ProtocolError) as exc:
        decode_server_line(line(obj))
    assert exc.value.code == "INVALID_FIELD"
    assert exc.value.fatal is False


@pytest.mark.parametrize(
    "obj",
    [{}, {"type": "dance"}, {"type": "login", "nick": "alice"}, {"type": "quit"}],
)
def test_server_decoder_rejects_client_message_types(obj):
    with pytest.raises(ProtocolError) as exc:
        decode_server_line(line(obj))
    assert exc.value.code == "UNKNOWN_TYPE"


def test_client_decoder_rejects_server_message_types():
    with pytest.raises(ProtocolError) as exc:
        decode_line(line({"type": "ok", "ref": "login"}))
    assert exc.value.code == "UNKNOWN_TYPE"


def test_server_decoder_invalid_json_is_fatal():
    with pytest.raises(ProtocolError) as exc:
        decode_server_line(b"not json\n")
    assert exc.value.code == "INVALID_JSON"
    assert exc.value.fatal is True


def test_server_decoder_too_large_is_fatal():
    with pytest.raises(ProtocolError) as exc:
        decode_server_line(b"x" * MAX_MESSAGE_SIZE + b"\n")
    assert exc.value.code == "MESSAGE_TOO_LARGE"
