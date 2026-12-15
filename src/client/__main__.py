import argparse
import asyncio
import os
import sys
import threading

from client.client import ChatClient


def start_stdin_thread(loop: asyncio.AbstractEventLoop, lines: asyncio.Queue) -> None:
    """Read the keyboard in a background thread and pass each line to the event loop."""

    def read_stdin() -> None:
        try:
            for line in sys.stdin:
                loop.call_soon_threadsafe(lines.put_nowait, line)
            loop.call_soon_threadsafe(lines.put_nowait, None)  # end of input
        except RuntimeError:  # the event loop is already closed
            pass

    threading.Thread(target=read_stdin, daemon=True).start()


async def main(host: str, port: int) -> None:
    lines: asyncio.Queue[str | None] = asyncio.Queue()
    start_stdin_thread(asyncio.get_running_loop(), lines)
    print("Connecting... type /help for commands.")
    await ChatClient(host, port).run(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Chat client")
    parser.add_argument("--host", default="127.0.0.1", help="server address")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("CHAT_PORT", "9000")),
        help="server port (default: CHAT_PORT or 9000)",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    try:
        asyncio.run(main(args.host, args.port))
    except OSError as err:
        print(f"cannot connect to {args.host}:{args.port}: {err}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        pass
