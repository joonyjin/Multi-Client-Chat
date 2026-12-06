"""Per-connection state."""

import asyncio
from dataclasses import dataclass, field


@dataclass(eq=False)
class Session:
    writer: asyncio.StreamWriter
    nick: str | None = None
    rooms: set[str] = field(default_factory=set)
