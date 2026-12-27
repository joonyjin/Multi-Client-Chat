"""Asyncio TCP server: accepts connections and tracks connected clients."""
import os

import asyncio
import logging
import time

from common.protocol import MAX_MESSAGE_SIZE, ProtocolError, decode_line, encode, too_large_error
from server.session import Session

logger = logging.getLogger(__name__)

# A client with more unsent data than this cannot keep up and is disconnected.
MAX_WRITE_BUFFER = 256 * 1024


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

    def room_members(self, room: str) -> set[str]:
        return {s.nick for s in self._rooms.get(room, set()) if s.nick is not None}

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
                try:
                    message = await self._read_message(reader)
                except ProtocolError as err:
                    self._send_error(session, err.code, err.message)
                    if err.fatal:
                        break
                    continue
                if message is None or message["type"] == "quit":
                    break
                self._dispatch(session, message)
        except ConnectionError:
            logger.info("connection lost: %s", peer)
        except Exception:
            logger.exception("unexpected error, closing connection: %s", peer)
        finally:
            self._cleanup(session)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            logger.info("disconnected: %s", peer)

    async def _read_message(self, reader: asyncio.StreamReader) -> dict | None:
        """Read one message. Returns None when the client closed the connection."""
        try:
            line = await reader.readline()
        except ValueError:
            # The line is longer than the stream limit without a newline.
            raise too_large_error() from None
        if not line:
            return None
        return decode_line(line)

    # --- message handlers (no await inside, so state changes cannot interleave) ---

    def _dispatch(self, session: Session, message: dict) -> None:
        msg_type = message["type"]
        if msg_type == "login":
            self._handle_login(session, message)
        elif session.nick is None:
            self._send_error(session, "NOT_LOGGED_IN", "login first")
        elif msg_type == "join":
            self._handle_join(session, message)
        elif msg_type == "leave":
            self._handle_leave(session, message)
        elif msg_type == "msg":
            self._handle_msg(session, message)

    def _handle_login(self, session: Session, message: dict) -> None:
        if session.nick is not None:
            self._send_error(session, "ALREADY_LOGGED_IN", "already logged in")
            return
        nick = message["nick"]
        if nick in self._nicks:
            self._send_error(session, "NICK_TAKEN", "nickname already in use")
            return
        session.nick = nick
        self._nicks[nick] = session
        self._send(session, {"type": "ok", "ref": "login"})

    def _handle_join(self, session: Session, message: dict) -> None:
        room = message["room"]
        if room in session.rooms:
            self._send_error(session, "ALREADY_IN_ROOM", "already in that room")
            return
        session.rooms.add(room)
        self._rooms.setdefault(room, set()).add(session)
        self._send(session, {"type": "ok", "ref": "join"})
        self._broadcast(room, self._room_event("join", room, session), exclude=session)

    def _handle_leave(self, session: Session, message: dict) -> None:
        room = message["room"]
        if room not in session.rooms:
            self._send_error(session, "NOT_IN_ROOM", "not in that room")
            return
        self._remove_from_room(session, room)
        self._send(session, {"type": "ok", "ref": "leave"})
        self._broadcast(room, self._room_event("leave", room, session), exclude=session)

    def _handle_msg(self, session: Session, message: dict) -> None:
        room = message["room"]
        if room not in session.rooms:
            self._send_error(session, "NOT_IN_ROOM", "not in that room")
            return
        self._send(session, {"type": "ok", "ref": "msg"})
        self._broadcast(
            room,
            {
                "type": "msg",
                "room": room,
                "from": session.nick,
                "text": message["text"],
                "ts": int(time.time()),
            },
            exclude=session,
        )

    # --- state helpers ---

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
            self._broadcast(room, self._room_event("leave", room, session), exclude=session)
        if session.nick is not None and self._nicks.get(session.nick) is session:
            del self._nicks[session.nick]
        self._sessions.discard(session)

    # --- sending ---

    @staticmethod
    def _room_event(kind: str, room: str, session: Session) -> dict:
        return {"type": "event", "kind": kind, "room": room, "nick": session.nick}

    def _broadcast(self, room: str, message: dict, exclude: Session | None = None) -> None:
        for member in list(self._rooms.get(room, set())):
            if member is not exclude:
                self._send(member, message)

    def _send(self, session: Session, message: dict) -> None:
        """Hand a message to the socket without waiting. Slow clients are disconnected."""
        transport = session.writer.transport
        if transport.is_closing():
            return
        if transport.get_write_buffer_size() > MAX_WRITE_BUFFER:
            logger.warning("dropping slow client: %s", session.nick)
            transport.abort()
            return
        session.writer.write(encode(message))

    def _send_error(self, session: Session, code: str, message: str) -> None:
        self._send(session, {"type": "error", "code": code, "message": message})
