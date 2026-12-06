import asyncio
import pytest
import json

from common.protocol import encode
from server.server import ChatServer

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
