
# chat-system

TCP-based multi-client chat server (Python, asyncio).

## Development

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev]"
    pytest
    ruff check .

See docs/ for the protocol specification and design decisions.

## Run with Docker

    docker build -t chat-server:dev .
    docker run --rm -p 9000:9000 chat-server:dev

Configuration (environment variables):

| Variable | Default | Description |
|----------|---------|-------------|
| `CHAT_HOST` | `0.0.0.0` | Listen address |
| `CHAT_PORT` | `9000` | Listen port |
| `CHAT_LOG_LEVEL` | `INFO` | Logging level |

Connect with the CLI client: `python -m client --port 9000`
