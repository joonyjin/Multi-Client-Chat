"""Asyncio TCP server: accepts connections and tracks connected clients."""

import asyncio
import logging

from common.protocol import MAX_MESSAGE_SIZE, ProtocolError, decode_line, encode

logger = logging.getLogger(__name__)


class ChatServer:
    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self.host = host
        self.port = port
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    @property
    def connection_count(self) -> int:
        return len(self._writers)

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle_client, self.host, self.port, limit=MAX_MESSAGE_SIZE
        )
        self.port = self._server.sockets[0].getsockname()[1]
        logger.info("listening on %s:%d", self.host, self.port)

    async def serve_forever(self) -> None:
        if self._server is None:
            raise RuntimeError("server is not started")
        await self._server.serve_forever()

    async def stop(self) -> None:
        if self._server is None:
            return
        self._server.close()
        for writer in list(self._writers):
            writer.close()
        await self._server.wait_closed()
        self._server = None

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer = writer.get_extra_info("peername")
        self._writers.add(writer)
        logger.info("connected: %s", peer)
        try:
            while True:
                line = await reader.readline()
                if not line:  # b"" means the client closed the connection
                    break
                try:
                    message = decode_line(line)
                except ProtocolError as err:
                    await self._send(
                        writer, {"type": "error", "code": err.code, "message": err.message}
                    )
                    if err.fatal:
                        break
                    continue
                if message["type"] == "quit":
                    break
                # login, join, leave, msg are handled in later stories (MCS-4, MCS-3)
        except ConnectionError:
            logger.info("connection lost: %s", peer)
        finally:
            self._writers.discard(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            logger.info("disconnected: %s", peer)
    async def _send(self, writer: asyncio.StreamWriter, message: dict) -> None:
        writer.write(encode(message))
        await writer.drain()
