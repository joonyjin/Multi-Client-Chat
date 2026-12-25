# System Architecture Design

Dec 26, 2026 · @Hyungjoon Jin

The system follows a client–server architecture: the server runs on a Linux host (natively or in Docker), and clients run from a terminal on any machine. The protocol, the current design, and how the code is organized are described below. The wire-level details live in [protocol.md](protocol.md); the decisions behind them are recorded in [docs/adr/](adr/).

## 1. System structure

Terminal clients connect to a single server over TCP and exchange JSON Lines messages. The QA layer (Pytest) is not a module inside the server; it is a separate test environment that verifies the server from the outside, in-process or over real sockets.

```mermaid
flowchart TB
  subgraph CL["Client Layer"]
    direction LR
    A["CLI Client<br/>python -m client"]
    B["CLI Client<br/>--host / --port"]
  end
  subgraph SV["Server (python -m server)"]
    CH["Connection Handler<br/>server/server.py: ChatServer._handle_client"]
    CD["Protocol Codec<br/>common/protocol.py: decode_line, encode"]
    DP["Message Dispatcher<br/>_dispatch → login / join / leave / msg"]
    ST["Session State<br/>Session · _nicks · _rooms"]
    BM["Broadcast / Send<br/>_broadcast · _send (MAX_WRITE_BUFFER)"]
    LG["Logging<br/>stdout, CHAT_LOG_LEVEL"]
  end
  QA["QA Layer<br/>pytest: tests/"]
  CL <-->|"TCP · JSON Lines"| CH
  CH --> CD --> DP --> ST --> BM
  BM -->|"TCP · JSON Lines"| CL
  QA -.->|"tests the server from outside"| SV
```

| Component | Module | Responsibility |
| --- | --- | --- |
| Connection Handler | `src/server/server.py` (`ChatServer._handle_client`, `_read_message`) | Accept TCP connections, read one line at a time, clean up on disconnect |
| Protocol Codec | `src/common/protocol.py` | Decode and validate client/server messages, encode outgoing messages |
| Message Dispatcher | `ChatServer._dispatch` and `_handle_login`, `_handle_join`, `_handle_leave`, `_handle_msg` | Apply the protocol rules to server state and reply |
| Session State | `src/server/session.py` (`Session`), `ChatServer._sessions`, `_nicks`, `_rooms` | Track connections, unique nicknames, and room membership |
| Broadcaster | `ChatServer._broadcast`, `_send` | Fan out room messages and join/leave events without blocking; drop slow clients |
| Entry point | `src/server/__main__.py` | Read environment variables, install signal handlers, start/stop the server |
| CLI client | `src/client/__main__.py`, `client.py`, `commands.py`, `display.py` | Interactive terminal client: read keyboard input, send commands, render server messages |
| QA | `tests/` | Automated tests for protocol, server, client, and the server process |

## 2. Communication protocol

TCP delivers a continuous byte stream, so the protocol uses **JSON Lines** framing: one message is one compact JSON object followed by `\n`, encoded as UTF-8. Non-ASCII characters are written unescaped (`ensure_ascii=False`). The maximum message size is **8192 bytes**, including the trailing newline (see [ADR 0001](adr/0001-framing.md)). Unknown extra fields are ignored.

The full specification, examples, and the example session are in [protocol.md](protocol.md). Summary:

Client → Server:

| type | Fields | Description |
| --- | --- | --- |
| `login` | `nick` | Register a nickname; must be unique among connected clients |
| `join` | `room` | Join a room (rooms are created on first join) |
| `leave` | `room` | Leave a room (removed when the last member leaves) |
| `msg` | `room`, `text` | Send a message to a room the client is a member of |
| `quit` | none | Close the session gracefully |

Server → Client:

| type | Fields | Description |
| --- | --- | --- |
| `ok` | `ref` | The request of type `ref` (`login`, `join`, `leave`, `msg`) succeeded |
| `error` | `code`, `message` | The request failed |
| `msg` | `room`, `from`, `text`, `ts` | A broadcast message; `ts` is a Unix timestamp in seconds |
| `event` | `kind`, `room`, `nick` | Room event, `kind` is `join` or `leave` |

Field rules (validated in `src/common/protocol.py`):

| Field | Rule |
| --- | --- |
| `nick` | 3–16 characters, `[A-Za-z0-9]` only |
| `room` | 1–32 characters, `[a-z0-9-]` only |
| `text` | 1–1000 characters (characters, not bytes) |

Errors (`code` values):

| Code | Fatal | Meaning |
| --- | --- | --- |
| `INVALID_JSON` | yes | Line is not UTF-8 JSON or not a JSON object |
| `MESSAGE_TOO_LARGE` | yes | Line exceeds 8192 bytes |
| `UNKNOWN_TYPE` | no | Missing or unsupported `type` |
| `INVALID_FIELD` | no | A required field is missing or invalid |
| `NOT_LOGGED_IN` | no | Request requires login first |
| `ALREADY_LOGGED_IN` | no | `login` sent twice on the same connection |
| `NICK_TAKEN` | no | Nickname already in use |
| `ALREADY_IN_ROOM` | no | `join` for a room the client is already in |
| `NOT_IN_ROOM` | no | `leave` or `msg` for a room the client is not in |

After a fatal error the server sends the `error` message and closes the connection; non-fatal errors keep the connection open.

Connection state:

```text
CONNECTED --login--> LOGGED_IN --join--> member of one or more rooms
```

In `CONNECTED`, only `login` and `quit` are accepted. A client can be a member of several rooms at once.

## 3. Server design

The server is one asyncio process (`ChatServer` in `src/server/server.py`).

- **Startup** (`src/server/__main__.py`): reads `CHAT_HOST` (default `0.0.0.0`), `CHAT_PORT` (default `9000`), and `CHAT_LOG_LEVEL` (default `INFO`). `asyncio.start_server` is called with `limit=MAX_MESSAGE_SIZE`, so a line longer than 8192 bytes without a newline raises `ValueError`, which the handler converts into the fatal `MESSAGE_TOO_LARGE` error.
- **State**: `_sessions` (all open `Session` objects), `_nicks` (nickname → `Session`), `_rooms` (room name → set of `Session`). A `Session` (`src/server/session.py`) holds the stream writer, the nickname, and the set of joined rooms.
- **Read loop**: `_handle_client` reads one line, calls `decode_line`, and dispatches the message. A `ProtocolError` produces an `error` reply; the loop stops if the error is fatal. EOF or `quit` ends the loop. `ConnectionError` is treated as a normal disconnect; any other exception is logged with `logger.exception` and closes only that connection. `_cleanup` removes the session from every room (broadcasting a `leave` event for each), releases the nickname, and drops the session.
- **Synchronous handlers**: `_dispatch` and the `_handle_*` methods contain no `await`, so state cannot change between a validation check and the state update it protects.
- **Broadcasting**: `msg` is sent to every other member of the room (the sender gets `ok` instead, not its own message back); `join` and `leave` are sent as `event` messages to the other members. `_send` uses non-blocking `writer.write()`. If the transport is already closing the message is skipped; if the unsent buffer exceeds `MAX_WRITE_BUFFER` (256 KiB) the client is considered slow and disconnected with `transport.abort()` (see [ADR 0002](adr/0002-slow-clients.md)).
- **Graceful shutdown**: `SIGINT` and `SIGTERM` set an `asyncio.Event`. `main()` wakes up, logs `shutting down`, calls `ChatServer.stop()` (closes the listening socket and all client writers), and exits cleanly.
- **Logging**: Python `logging` to stdout with format `%(asctime)s %(levelname)s %(name)s: %(message)s`.

## 4. Client design

`python -m client` runs the interactive terminal client in `src/client/`.

- **Entry point** (`src/client/__main__.py`): arguments `--host` (default `127.0.0.1`) and `--port` (default `CHAT_PORT` or `9000`). A daemon thread reads `sys.stdin` and puts each line into an `asyncio.Queue`; Ctrl+D pushes `None`, which is sent as `quit`. If the connection cannot be opened the client prints `cannot connect to host:port: ...` to stderr and exits with status 1.
- **`ChatClient`** (`src/client/client.py`): opens the connection with `limit=MAX_MESSAGE_SIZE` and runs a receive loop and a send loop until one of them ends.
  - The receive loop reads lines, validates them with `decode_server_line`, and prints them with `format_message`. A malformed server message is reported as `* ignored an invalid message from the server: ...` (non-fatal ones are skipped, fatal ones end the loop).
  - The send loop skips blank lines, handles `/help` locally, converts other lines with `parse_command` (`src/client/commands.py`), and writes the encoded message. Command errors are reported locally as `! ...` and nothing is sent. On `quit` it prints `* bye`.
  - If the server closes the connection the client prints `* connection closed by server` (suppressed when the user already typed `/quit`).
- **Commands** (`src/client/commands.py`): `/login <nick>`, `/join <room>`, `/leave <room>`, `/msg <room> <text>`, `/help`, `/quit`. Input that does not start with `/` or has the wrong number of arguments is rejected locally with a usage hint; field rules (nickname/room format, text length) are enforced by the server.
- **Display** (`src/client/display.py`): `ok` → `* <ref> ok`, `error` → `! <code>: <message>`, `msg` → `[<room>] <from>: <text>`, `event` → `* <nick> joined|left <room>`.
- **Legacy prototype**: `src/client/main.py` is an early standalone client (default port 55555, forwards raw lines) that is not used by `python -m client` and is not imported anywhere. It is kept for reference only.

## 5. Configuration

| Variable | Default | Where it is read | Description |
| --- | --- | --- | --- |
| `CHAT_HOST` | `0.0.0.0` | `src/server/__main__.py` | Listen address |
| `CHAT_PORT` | `9000` | `src/server/__main__.py`, `src/client/__main__.py` | Server listen port; default `--port` for the client |
| `CHAT_LOG_LEVEL` | `INFO` | `src/server/__main__.py` | Server logging level |

## 6. Deployment (Docker)

The `Dockerfile` is a two-stage build on `python:3.14-slim`:

1. **builder**: creates `/opt/venv` and runs `pip install .` from `pyproject.toml` and `src/`.
2. **runtime**: copies only `/opt/venv`, sets `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1`, `CHAT_HOST=0.0.0.0`, `CHAT_PORT=9000`, creates user `chat` (uid `10001`, no home), switches to that user, exposes `9000`, and starts with `python -m server`.

`.dockerignore` keeps `.venv/`, `.git/`, tests, docs, caches, and markdown files out of the build context. The image ships the server only; run the CLI client on the host and connect to the published port.

```bash
docker build -t chat-server:dev .
docker run --rm -p 9000:9000 chat-server:dev
```

Docker Compose uses `docker-compose.yml` at the repository root. It defines a single service, `server`, which builds from `.` (the same `Dockerfile`), publishes `9000:9000`, sets `CHAT_HOST=0.0.0.0`, `CHAT_PORT=9000`, and `CHAT_LOG_LEVEL=INFO`, health-checks the container every 10 seconds with a Python socket connect to `127.0.0.1:9000` (the image has no `curl`), and uses `restart: unless-stopped`.

```bash
docker compose up --build   # build and start the server
docker compose down         # stop and remove the container
```

## 7. Python project structure

```text
Multi-Client-Chat/
├── src/
│   ├── common/
│   │   ├── __init__.py
│   │   └── protocol.py          # JSON Lines codec, validation, error codes
│   ├── server/
│   │   ├── __init__.py
│   │   ├── __main__.py          # env vars, signals, logging, python -m server
│   │   ├── server.py            # ChatServer: connection loop, dispatch, broadcast
│   │   └── session.py           # Session dataclass
│   └── client/
│       ├── __init__.py
│       ├── __main__.py          # argparse, stdin thread, python -m client
│       ├── client.py            # ChatClient: receive/send loops
│       ├── commands.py          # slash commands → protocol messages
│       ├── display.py           # server message → terminal line
│       └── main.py              # legacy prototype (unused)
├── tests/
│   ├── test_protocol.py         # codec and field validation, both directions
│   ├── test_server.py           # lifecycle, login, rooms, broadcast, slow clients
│   ├── test_client.py           # end-to-end client against a real server
│   ├── test_command.py          # slash command parsing
│   ├── test_display.py          # output formatting
│   └── test_server_process.py   # SIGTERM graceful exit of python -m server
├── docs/
│   ├── SRS.md                   # link to the Jira wiki page
│   ├── architecture.md          # this document
│   ├── protocol.md              # protocol specification (v1, draft)
│   ├── runbook.md               # placeholder (empty)
│   └── adr/
│       ├── 0001-framing.md      # JSON Lines framing, 8192-byte limit
│       └── 0002-slow-clients.md # MAX_WRITE_BUFFER and dropping slow clients
├── Dockerfile                   # multi-stage, non-root runtime
├── docker-compose.yml           # compose service: server (build ., 9000:9000, healthcheck)
├── .dockerignore
├── .gitignore
├── pyproject.toml               # package metadata, pytest and ruff settings
└── README.md
```

- `src/common/`: the communication specification shared by server and client.
- `src/server/`: the server program (`python -m server`).
- `src/client/`: the terminal client (`python -m client`).
- `tests/`: automated tests (Pytest, `pytest-asyncio` in `auto` mode).
- `docs/`: project documents.

The packages `common`, `server`, and `client` are installed from `src/` (`pip install -e ".[dev]"`), so both programs are started as modules (`python -m server`, `python -m client`). There is no `requirements.txt`; dependencies are declared in `pyproject.toml` (`dependencies = []`, dev extras `pytest`, `pytest-asyncio`, `ruff`).

## 8. Tests and lint

| Command | Purpose |
| --- | --- |
| `pytest` | Run the test suite |
| `ruff check .` | Lint (line length 100, rules `E`, `F`, `I`, `B`) |

`pyproject.toml` sets `testpaths = ["tests"]` and `asyncio_mode = "auto"`. The suite has 6 test files with 64 test functions (122 cases including parametrization), all passing, and `ruff check .` is clean. There is no CI workflow in the repository yet; both commands are run locally.

## 9. Git workflow

`main` is the only long-lived branch; there is no `develop` branch.

```text
main
  │
  └── feature/MCS-<number>-<slug>   (short-lived)
       │
       └── pull request → merged into main
```

- `main`: the stable version; every merged change arrived through a pull request titled `MCS-<number>: <summary>`.
- `feature/MCS-<number>-<slug>`: one branch per Jira issue (for example `feature/MCS-19-dockerfile`).

Include the Jira issue ID (`MCS-<number>`) in the branch name, the commit title, and the PR title.

