import asyncio
import json
from unittest.mock import MagicMock

import pytest

from common.protocol import decode_server_line, encode
from server.server import MAX_WRITE_BUFFER, ChatServer
from server.session import Session


@pytest.fixture
async def server():
    srv = ChatServer("127.0.0.1", 0)
    await srv.start()
    yield srv
    await srv.stop()


@pytest.fixture
async def connect(server):
    opened = []

    async def _connect():
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        opened.append(writer)
        return reader, writer

    yield _connect
    for writer in opened:
        writer.close()


async def wait_until(predicate, timeout=2.0):
    """Poll until predicate() is true. Server-side work happens asynchronously."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


async def test_accepts_multiple_connections(server, connect):
    for _ in range(3):
        await connect()
    await wait_until(lambda: server.connection_count == 3)


async def test_client_disconnect_is_cleaned_up(server, connect):
    _, writer = await connect()
    await wait_until(lambda: server.connection_count == 1)
    writer.close()
    await wait_until(lambda: server.connection_count == 0)


async def read_json(reader):
    line = await asyncio.wait_for(reader.readline(), timeout=2)
    return json.loads(line)


async def test_quit_closes_connection(server, connect):
    reader, writer = await connect()
    writer.write(encode({"type": "quit"}))
    await writer.drain()
    assert await asyncio.wait_for(reader.read(), timeout=2) == b""
    await wait_until(lambda: server.connection_count == 0)


async def test_invalid_json_is_fatal(server, connect):
    reader, writer = await connect()
    writer.write(b"not json\n")
    await writer.drain()
    reply = await read_json(reader)
    assert reply["type"] == "error"
    assert reply["code"] == "INVALID_JSON"
    assert await asyncio.wait_for(reader.read(), timeout=2) == b""


async def test_non_fatal_error_keeps_connection_open(server, connect):
    reader, writer = await connect()
    for _ in range(2):
        writer.write(encode({"type": "dance"}))
        await writer.drain()
        assert (await read_json(reader))["code"] == "UNKNOWN_TYPE"
    assert server.connection_count == 1


async def test_partial_line_is_buffered_until_newline(server, connect):
    reader, writer = await connect()
    writer.write(b'{"type":"da')
    await writer.drain()
    await asyncio.sleep(0.05)
    writer.write(b'nce"}\n')
    await writer.drain()
    assert (await read_json(reader))["code"] == "UNKNOWN_TYPE"


async def test_abnormal_disconnect_does_not_affect_others(server, connect):
    _, writer_a = await connect()
    reader_b, writer_b = await connect()
    await wait_until(lambda: server.connection_count == 2)

    writer_a.transport.abort()  # drop without a clean close, like a crash
    await wait_until(lambda: server.connection_count == 1)

    writer_b.write(encode({"type": "dance"}))
    await writer_b.drain()
    assert (await read_json(reader_b))["code"] == "UNKNOWN_TYPE"


async def request(reader, writer, message):
    writer.write(encode(message))
    await writer.drain()
    return await read_json(reader)


async def login(reader, writer, nick):
    reply = await request(reader, writer, {"type": "login", "nick": nick})
    assert reply == {"type": "ok", "ref": "login"}


async def join(reader, writer, room):
    reply = await request(reader, writer, {"type": "join", "room": room})
    assert reply == {"type": "ok", "ref": "join"}


# --- login (FR-1) ---


async def test_login_success(server, connect):
    reader, writer = await connect()
    await login(reader, writer, "alice")


async def test_nick_must_be_unique(server, connect):
    reader_a, writer_a = await connect()
    reader_b, writer_b = await connect()
    await login(reader_a, writer_a, "alice")

    reply = await request(reader_b, writer_b, {"type": "login", "nick": "alice"})
    assert reply["code"] == "NICK_TAKEN"

    await login(reader_b, writer_b, "bob")  # the connection stays usable


async def test_login_twice_is_rejected(server, connect):
    reader, writer = await connect()
    await login(reader, writer, "alice")
    reply = await request(reader, writer, {"type": "login", "nick": "bob"})
    assert reply["code"] == "ALREADY_LOGGED_IN"


async def test_nick_is_released_on_disconnect(server, connect):
    reader_a, writer_a = await connect()
    await login(reader_a, writer_a, "alice")
    writer_a.close()
    await wait_until(lambda: server.connection_count == 0)

    reader_b, writer_b = await connect()
    await login(reader_b, writer_b, "alice")


@pytest.mark.parametrize(
    "message",
    [
        {"type": "join", "room": "general"},
        {"type": "leave", "room": "general"},
        {"type": "msg", "room": "general", "text": "hi"},
    ],
)
async def test_requires_login(server, connect, message):
    reader, writer = await connect()
    reply = await request(reader, writer, message)
    assert reply["code"] == "NOT_LOGGED_IN"


# --- rooms (FR-2) ---


async def test_join_and_leave(server, connect):
    reader, writer = await connect()
    await login(reader, writer, "alice")

    await join(reader, writer, "general")
    assert server.room_members("general") == {"alice"}

    reply = await request(reader, writer, {"type": "leave", "room": "general"})
    assert reply == {"type": "ok", "ref": "leave"}
    assert server.room_count == 0  # an empty room is removed


async def test_join_same_room_twice_is_rejected(server, connect):
    reader, writer = await connect()
    await login(reader, writer, "alice")
    await join(reader, writer, "general")
    reply = await request(reader, writer, {"type": "join", "room": "general"})
    assert reply["code"] == "ALREADY_IN_ROOM"


async def test_leave_room_not_joined_is_rejected(server, connect):
    reader, writer = await connect()
    await login(reader, writer, "alice")
    reply = await request(reader, writer, {"type": "leave", "room": "general"})
    assert reply["code"] == "NOT_IN_ROOM"


async def test_client_can_be_in_multiple_rooms(server, connect):
    reader, writer = await connect()
    await login(reader, writer, "alice")
    await join(reader, writer, "room-a")
    await join(reader, writer, "room-b")
    assert server.room_members("room-a") == {"alice"}
    assert server.room_members("room-b") == {"alice"}


async def test_disconnect_removes_client_from_all_rooms(server, connect):
    reader_a, writer_a = await connect()
    reader_b, writer_b = await connect()
    await login(reader_a, writer_a, "alice")
    await login(reader_b, writer_b, "bob")
    await join(reader_a, writer_a, "general")
    await join(reader_a, writer_a, "other")
    await join(reader_b, writer_b, "general")
    assert server.room_members("general") == {"alice", "bob"}

    writer_a.close()
    await wait_until(lambda: server.room_members("general") == {"bob"})
    assert server.room_members("other") == set()


async def join_room(connect, nick, room="general"):
    reader, writer = await connect()
    await login(reader, writer, nick)
    await join(reader, writer, room)
    return reader, writer


# --- join/leave events (FR-4) ---


async def test_join_event_is_sent_to_other_members(server, connect):
    reader_a, _ = await join_room(connect, "alice")
    await join_room(connect, "bob")
    event = await read_json(reader_a)
    assert event == {"type": "event", "kind": "join", "room": "general", "nick": "bob"}


async def test_leave_event_is_sent_to_remaining_members(server, connect):
    reader_a, _ = await join_room(connect, "alice")
    reader_b, writer_b = await join_room(connect, "bob")
    await read_json(reader_a)  # bob's join event

    reply = await request(reader_b, writer_b, {"type": "leave", "room": "general"})
    assert reply == {"type": "ok", "ref": "leave"}
    event = await read_json(reader_a)
    assert event == {"type": "event", "kind": "leave", "room": "general", "nick": "bob"}


async def test_disconnect_sends_leave_event(server, connect):
    reader_a, _ = await join_room(connect, "alice")
    _, writer_b = await join_room(connect, "bob")
    await read_json(reader_a)  # bob's join event

    writer_b.close()
    event = await read_json(reader_a)
    assert event["kind"] == "leave"
    assert event["nick"] == "bob"


# --- broadcast (FR-3) ---


async def test_message_is_broadcast_to_other_members(server, connect):
    reader_a, writer_a = await join_room(connect, "alice")
    reader_b, _ = await join_room(connect, "bob")
    reader_c, _ = await join_room(connect, "carol")
    await read_json(reader_a)  # bob joined
    await read_json(reader_a)  # carol joined
    await read_json(reader_b)  # carol joined

    reply = await request(reader_a, writer_a, {"type": "msg", "room": "general", "text": "hello"})
    assert reply == {"type": "ok", "ref": "msg"}

    for reader in (reader_b, reader_c):
        msg = await read_json(reader)
        assert msg["type"] == "msg"
        assert msg["room"] == "general"
        assert msg["from"] == "alice"
        assert msg["text"] == "hello"
        assert isinstance(msg["ts"], int)

    # the sender does not receive its own message back
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(reader_a.readline(), timeout=0.1)


async def test_message_is_not_sent_to_other_rooms(server, connect):
    reader_a, writer_a = await join_room(connect, "alice", "room-a")
    reader_b, _ = await join_room(connect, "bob", "room-a")
    reader_c, _ = await join_room(connect, "carol", "room-b")
    await read_json(reader_a)  # bob joined room-a

    await request(reader_a, writer_a, {"type": "msg", "room": "room-a", "text": "hi"})
    assert (await read_json(reader_b))["text"] == "hi"
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(reader_c.readline(), timeout=0.1)


async def test_msg_to_room_not_joined_is_rejected(server, connect):
    reader, writer = await connect()
    await login(reader, writer, "alice")
    reply = await request(reader, writer, {"type": "msg", "room": "general", "text": "hi"})
    assert reply["code"] == "NOT_IN_ROOM"


# --- robustness (NFR-3) ---


async def test_broadcast_survives_abnormal_disconnect(server, connect):
    reader_a, writer_a = await join_room(connect, "alice")
    _, writer_b = await join_room(connect, "bob")
    reader_c, _ = await join_room(connect, "carol")
    await read_json(reader_a)  # bob joined
    await read_json(reader_a)  # carol joined

    writer_b.transport.abort()  # bob crashes without a clean close
    await wait_until(lambda: server.room_members("general") == {"alice", "carol"})
    assert (await read_json(reader_a))["kind"] == "leave"
    assert (await read_json(reader_c))["kind"] == "leave"

    reply = await request(
        reader_a, writer_a, {"type": "msg", "room": "general", "text": "still here"}
    )
    assert reply["type"] == "ok"
    assert (await read_json(reader_c))["text"] == "still here"


def test_slow_client_is_dropped():
    srv = ChatServer()
    writer = MagicMock()
    writer.transport.is_closing.return_value = False
    writer.transport.get_write_buffer_size.return_value = MAX_WRITE_BUFFER + 1
    session = Session(writer)

    srv._send(session, {"type": "ok", "ref": "msg"})

    writer.transport.abort.assert_called_once()
    writer.write.assert_not_called()


# --- error handling (FR-5, NFR-3) ---


async def test_oversized_line_is_rejected_and_connection_closed(server, connect):
    reader, writer = await connect()
    writer.write(b"x" * 10_000 + b"\n")
    await writer.drain()
    reply = await read_json(reader)
    assert reply["code"] == "MESSAGE_TOO_LARGE"
    assert await asyncio.wait_for(reader.read(), timeout=2) == b""
    await wait_until(lambda: server.connection_count == 0)


async def test_line_without_newline_does_not_affect_other_clients(server, connect):
    reader_a, writer_a = await connect()
    reader_b, writer_b = await connect()
    writer_a.write(b"x" * 10_000)  # no newline at all
    await writer_a.drain()
    assert (await read_json(reader_a))["code"] == "MESSAGE_TOO_LARGE"
    await login(reader_b, writer_b, "bob")


async def test_invalid_field_is_non_fatal(server, connect):
    reader, writer = await connect()
    reply = await request(reader, writer, {"type": "login", "nick": "ab"})
    assert reply["code"] == "INVALID_FIELD"
    await login(reader, writer, "alice")  # the connection is still usable


async def test_unexpected_error_only_closes_that_connection(server, connect, monkeypatch):
    reader_a, writer_a = await connect()
    reader_b, writer_b = await connect()
    await login(reader_a, writer_a, "alice")
    await login(reader_b, writer_b, "bob")

    original_dispatch = server._dispatch

    def faulty_dispatch(session, message):
        if session.nick == "alice":
            raise RuntimeError("simulated bug")
        original_dispatch(session, message)

    monkeypatch.setattr(server, "_dispatch", faulty_dispatch)

    writer_a.write(encode({"type": "join", "room": "general"}))
    await writer_a.drain()
    assert await asyncio.wait_for(reader_a.read(), timeout=2) == b""
    await wait_until(lambda: server.connection_count == 1)

    await join(reader_b, writer_b, "general")  # bob is unaffected


async def read_decoded(reader):
    return decode_server_line(await asyncio.wait_for(reader.readline(), timeout=2))


async def ask(reader, writer, message):
    writer.write(encode(message))
    await writer.drain()
    return await read_decoded(reader)


async def test_everything_the_server_sends_passes_the_client_decoder(server, connect):
    reader_a, writer_a = await connect()
    reader_b, writer_b = await connect()

    assert (await ask(reader_a, writer_a, {"type": "login", "nick": "alice"}))["type"] == "ok"
    assert (await ask(reader_a, writer_a, {"type": "join", "room": "general"}))["type"] == "ok"
    assert (await ask(reader_b, writer_b, {"type": "login", "nick": "bob"}))["type"] == "ok"
    assert (await ask(reader_b, writer_b, {"type": "join", "room": "general"}))["type"] == "ok"
    assert (await read_decoded(reader_a))["kind"] == "join"

    msg = {"type": "msg", "room": "general", "text": "hello"}
    assert (await ask(reader_a, writer_a, msg))["type"] == "ok"
    assert (await read_decoded(reader_b))["type"] == "msg"

    assert (await ask(reader_b, writer_b, {"type": "leave", "room": "general"}))["type"] == "ok"
    assert (await read_decoded(reader_a))["kind"] == "leave"

    error = await ask(reader_a, writer_a, {"type": "dance"})
    assert error["type"] == "error"
