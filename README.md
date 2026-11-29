
# chat-system

TCP-based multi-client chat server (Python, asyncio).

## Development

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev]"
    pytest
    ruff check .

See docs/ for the protocol specification and design decisions.
