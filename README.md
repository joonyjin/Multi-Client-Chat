# chat-system

TCP-based multi-client chat server and terminal client (Python, asyncio) with a JSON Lines protocol.

- Server: `python -m server` — unique nicknames, rooms, room broadcasts, join/leave events, slow-client protection, graceful shutdown
- Client: `python -m client` — interactive terminal client (`/login`, `/join`, `/leave`, `/msg`, `/help`, `/quit`)
- Docker image and `docker-compose.yml` for running the server

## Requirements

- Python 3.12+ (the Docker image uses `python:3.14-slim`)
- Docker (optional, for the container image and Docker Compose)

## Development

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev]"
    pytest
    ruff check .

## Run locally

Start the server in one terminal:

    source .venv/bin/activate
    python -m server

It listens on `0.0.0.0:9000` by default. Connect a client from another terminal:

    source .venv/bin/activate
    python -m client
    python -m client --host 127.0.0.1 --port 9000

Client commands:

| Command | Description |
| --- | --- |
| `/login <nick>` | Log in (3–16 characters, letters and digits only) |
| `/join <room>` | Join a room (1–32 characters, lowercase letters, digits and `-`) |
| `/leave <room>` | Leave a room |
| `/msg <room> <text>` | Send a message to a room (1–1000 characters) |
| `/help` | Show the command list |
| `/quit` | Disconnect and exit |

Example session:

    $ python -m client
    Connecting... type /help for commands.
    /login alice
    * login ok
    /join general
    * join ok
    * bob joined general
    /msg general hello everyone
    * msg ok
    [general] bob: hi alice
    /quit
    * bye

## Run with Docker

    docker build -t chat-server:dev .
    docker run --rm -p 9000:9000 chat-server:dev

The `Dockerfile` is a multi-stage build: dependencies are installed into a virtual environment in the build stage, and the runtime stage contains only that environment, runs as non-root user `chat` (uid 10001), exposes port `9000`, and starts `python -m server`.

## Run with Docker Compose

`docker-compose.yml` at the repository root defines a single service, `server`:

```yaml
services:
  server:
    build: .
    ports:
      - "9000:9000"
    environment:
      CHAT_HOST: "0.0.0.0"
      CHAT_PORT: "9000"
      CHAT_LOG_LEVEL: "INFO"
    healthcheck:
      test: ["CMD", "python", "-c", "import socket; s=socket.create_connection(('127.0.0.1', 9000), 2); s.close()"]
      interval: 10s
      timeout: 3s
      retries: 3
    restart: unless-stopped
```

    docker compose up --build     # build the image and start the server
    python -m client --port 9000  # connect from the host (in the venv)
    docker compose down           # stop and remove the container

The health check uses Python instead of `curl`, because the runtime image does not include `curl`.

## Configuration

Environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `CHAT_HOST` | `0.0.0.0` | Server listen address |
| `CHAT_PORT` | `9000` | Server listen port; also the client's default `--port` |
| `CHAT_LOG_LEVEL` | `INFO` | Server logging level |

## Tests

The suite has 6 test files with 64 test functions (122 cases including parametrization):

| File | Covers |
| --- | --- |
| `tests/test_protocol.py` | Message encoding/decoding and field validation, client and server directions |
| `tests/test_server.py` | Connection lifecycle, login, rooms, broadcast, slow clients, error handling |
| `tests/test_client.py` | Client against a real server: commands, output, disconnect handling |
| `tests/test_command.py` | Slash command parsing |
| `tests/test_display.py` | Terminal output formatting |
| `tests/test_server_process.py` | Clean exit of `python -m server` on `SIGTERM` |

## Project layout

    Multi-Client-Chat/
    ├── src/
    │   ├── common/protocol.py       # JSON Lines codec, validation, error codes
    │   ├── server/                  # __main__.py, server.py, session.py
    │   └── client/                  # __main__.py, client.py, commands.py, display.py, main.py (legacy, unused)
    ├── tests/                       # pytest suite
    ├── docs/
    │   ├── architecture.md          # system design
    │   ├── protocol.md              # protocol specification
    │   ├── SRS.md                   # link to Jira wiki
    │   ├── runbook.md               # placeholder
    │   └── adr/                     # 0001-framing.md, 0002-slow-clients.md
    ├── Dockerfile
    ├── docker-compose.yml
    ├── .dockerignore
    ├── .gitignore
    ├── pyproject.toml
    └── README.md

## Docs

- [docs/architecture.md](docs/architecture.md) — system architecture and design
- [docs/protocol.md](docs/protocol.md) — protocol specification
- [docs/adr/0001-framing.md](docs/adr/0001-framing.md) — JSON Lines framing and the 8192-byte limit
- [docs/adr/0002-slow-clients.md](docs/adr/0002-slow-clients.md) — slow-client handling (`MAX_WRITE_BUFFER`)

