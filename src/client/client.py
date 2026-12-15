"""Interactive CLI client: prints what the server sends and sends what the user types."""

import asyncio
from collections.abc import Callable

from client.commands import HELP_TEXT, CommandError, parse_command
from client.display import format_message
from common.protocol import MAX_MESSAGE_SIZE, ProtocolError, decode_server_line, encode


class ChatClient:
    def __init__(self, host: str, port: int, output: Callable[[str], None] = print):
        self._host = host
        self._port = port
        self._output = output
        self._quitting = False

    async def run(self, lines: asyncio.Queue[str | None]) -> None:
        """Connect and run until the user quits or the server closes the connection.

        `lines` delivers what the user types. None means the input ended.
        """
        reader, writer = await asyncio.open_connection(
            self._host, self._port, limit=MAX_MESSAGE_SIZE
        )
        receiver = asyncio.create_task(self._receive_loop(reader))
        sender = asyncio.create_task(self._send_loop(lines, writer))
        try:
            done, _ = await asyncio.wait({receiver, sender}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()  # re-raise an unexpected error from a loop
        finally:
            for task in (receiver, sender):
                task.cancel()
            await asyncio.gather(receiver, sender, return_exceptions=True)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    async def _receive_loop(self, reader: asyncio.StreamReader) -> None:
        while True:
            try:
                raw = await reader.readline()
            except ValueError:
                self._output("* the server sent a line that is too long")
                return
            except ConnectionError:
                self._output("* connection lost")
                return
            if not raw:  # b"" means the server closed the connection
                if not self._quitting:
                    self._output("* connection closed by server")
                return
            try:
                message = decode_server_line(raw)
            except ProtocolError as err:
                self._output(f"* ignored an invalid message from the server: {err.message}")
                if err.fatal:
                    return
                continue
            self._output(format_message(message))

    async def _send_loop(
        self, lines: asyncio.Queue[str | None], writer: asyncio.StreamWriter
    ) -> None:
        while True:
            line = await lines.get()
            if line is None:  # end of input (Ctrl+D)
                message = {"type": "quit"}
            else:
                line = line.strip()
                if not line:
                    continue
                if line.lower() == "/help":
                    self._output(HELP_TEXT)
                    continue
                try:
                    message = parse_command(line)
                except CommandError as err:
                    self._output(f"! {err}")
                    continue

            quitting = message["type"] == "quit"
            if quitting:
                self._quitting = True
            try:
                writer.write(encode(message))
                await writer.drain()
            except ConnectionError:
                self._output("* connection lost")
                return
            if quitting:
                self._output("* bye")
                return
