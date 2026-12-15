import asyncio

import pytest

from client.client import ChatClient
from server.server import ChatServer


@pytest.fixture
async def server():
    srv = ChatServer("127.0.0.1", 0)
    await srv.start()
    yield srv
    await srv.stop()


async def wait_until(predicate, timeout=2.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


class Terminal:
    """Stands in for a user's terminal: records what the client prints and feeds it typed lines."""

    def __init__(self, port: int):
        self.output: list[str] = []
        self.lines: asyncio.Queue[str | None] = asyncio.Queue()
        self._client = ChatClient("127.0.0.1", port, output=self.output.append)
        self.task = asyncio.create_task(self._client.run(self.lines))

    def type(self, line: str | None) -> None:
        self.lines.put_nowait(line)

    async def close(self) -> None:
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


@pytest.fixture
async def new_terminal(server):
    terminals = []

    def _new() -> Terminal:
        terminal = Terminal(server.port)
        terminals.append(terminal)
        return terminal

    yield _new
    for terminal in terminals:
        await terminal.close()


async def test_replies_are_displayed(new_terminal):
    alice = new_terminal()
    alice.type("/login alice")
    alice.type("/join general")
    await wait_until(lambda: alice.output == ["* login ok", "* join ok"])


async def test_two_users_chat(new_terminal):
    alice = new_terminal()
    bob = new_terminal()
    alice.type("/login alice")
    alice.type("/join general")
    await wait_until(lambda: len(alice.output) == 2)

    bob.type("/login bob")
    bob.type("/join general")
    await wait_until(lambda: "* bob joined general" in alice.output)

    alice.type("/msg general hello there")
    await wait_until(lambda: "[general] alice: hello there" in bob.output)

    bob.type("/leave general")
    await wait_until(lambda: "* bob left general" in alice.output)


async def test_bad_command_is_reported_locally(new_terminal):
    alice = new_terminal()
    alice.type("hello")
    await wait_until(lambda: len(alice.output) == 1)
    assert alice.output[0].startswith("! ")


async def test_server_errors_are_displayed(new_terminal):
    alice = new_terminal()
    alice.type("/join general")
    await wait_until(lambda: alice.output == ["! NOT_LOGGED_IN: login first"])


async def test_help_is_shown_locally(new_terminal):
    alice = new_terminal()
    alice.type("/help")
    await wait_until(lambda: len(alice.output) == 1)
    assert alice.output[0].startswith("Commands:")


@pytest.mark.parametrize("ending", ["/quit", None])
async def test_quit_and_end_of_input_disconnect(new_terminal, server, ending):
    alice = new_terminal()
    await wait_until(lambda: server.connection_count == 1)
    alice.type(ending)
    await asyncio.wait_for(alice.task, timeout=2)
    assert alice.output[-1] == "* bye"
    await wait_until(lambda: server.connection_count == 0)


async def test_client_exits_when_server_closes(new_terminal, server):
    alice = new_terminal()
    await wait_until(lambda: server.connection_count == 1)
    await server.stop()
    await asyncio.wait_for(alice.task, timeout=2)
    assert alice.output[-1] == "* connection closed by server"


async def test_connection_refused_raises(server):
    port = server.port
    await server.stop()
    client = ChatClient("127.0.0.1", port, output=lambda line: None)
    with pytest.raises(OSError):
        await client.run(asyncio.Queue())
