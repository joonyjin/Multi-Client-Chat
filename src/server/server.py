"""Asyncio TCP server: accepts connections and tracks connected clients."""

import asyncio
import logging

from common.protocol import MAX_MESSAGE_SIZE, ProtocolError, decode_line, encode
from server.session import Session

logger = logging.getLogger(__name__)


class ChatServer:
    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self.host = host
        self.port = port
        self._server: asyncio.Server | None = None
        self._sessions: set[Session] = set()
        self._nicks: dict[str, Session] = {}
        self._rooms: dict[str, set[Session]] = {}

    @property
    def connection_count(self) -> int:
        return len(self._sessions)

    @property
    def room_count(self) -> int:
        return len(self._rooms)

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
        for session in list(self._sessions):
            session.writer.close()
        await self._server.wait_closed()
        self._server = None

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer = writer.get_extra_info("peername")
        session = Session(writer)
        self._sessions.add(session)
        logger.info("connected: %s", peer)
        try:
            while True:
                line = await reader.readline()
                if not line:  # b"" means the client closed the connection
                    break
                try:
                    message = decode_line(line)
                except ProtocolError as err:
                    await self._send_error(session, err.code, err.message)
                    if err.fatal:
                        break
                    continue
                if message["type"] == "quit":
                    break
                # login, join, leave, msg are handled in later stories (MCS-4, MCS-3)
                await self._dispatch(session, message)
        except ConnectionError:
            logger.info("connection lost: %s", peer)
        finally:
            self._cleanup(session)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            logger.info("disconnected: %s", peer)

    async def _dispatch(self, session: Session, message: dict) -> None:
        msg_type = message["type"]
        if msg_type == "login":
            await self._handle_login(session, message)
        elif session.nick is None:
            await self._send_error(session, "NOT_LOGGED_IN", "login first")
        elif msg_type == "join":
            await self._handle_join(session, message)
        elif msg_type == "leave":
            await self._handle_leave(session, message)
        # "msg" is handled in MCS-3 (broadcast)

    async def _handle_login(self, session: Session, message: dict) -> None:
        if session.nick is not None:
            await self._send_error(session, "ALREADY_LOGGED_IN", "already logged in")
            return
        nick = message["nick"]
        if nick in self._nicks:
            await self._send_error(session, "NICK_TAKEN", "nickname already in use")
            return
        session.nick = nick
        self._nicks[nick] = session
        await self._send(session, {"type": "ok", "ref": "login"})

    async def _handle_join(self, session: Session, message: dict) -> None:
        room = message["room"]
        if room in session.rooms:
            await self._send_error(session, "ALREADY_IN_ROOM", "already in that room")
            return
        session.rooms.add(room)
        self._rooms.setdefault(room, set()).add(session)
        await self._send(session, {"type": "ok", "ref": "join"})

    async def _handle_leave(self, session: Session, message: dict) -> None:
        room = message["room"]
        if room not in session.rooms:
            await self._send_error(session, "NOT_IN_ROOM", "not in that room")
            return
        self._remove_from_room(session, room)
        await self._send(session, {"type": "ok", "ref": "leave"})

    def _remove_from_room(self, session: Session, room: str) -> None:
        session.rooms.discard(room)
        members = self._rooms.get(room)
        if members is not None:
            members.discard(session)
            if not members:
                del self._rooms[room]  # remove empty rooms

    def _cleanup(self, session: Session) -> None:
        for room in list(session.rooms):
            self._remove_from_room(session, room)
        if session.nick is not None and self._nicks.get(session.nick) is session:
            del self._nicks[session.nick]
        self._sessions.discard(session)

    async def _send_error(self, session: Session, code: str, message: str) -> None:
        await self._send(session, {"type": "error", "code": code, "message": message})

    async def _send(self, session: Session, message: dict) -> None:
        session.writer.write(encode(message))
        await session.writer.drain()
