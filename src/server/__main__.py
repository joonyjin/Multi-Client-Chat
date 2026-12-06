import asyncio
import logging
import os

from server.server import ChatServer


async def main() -> None:
    host = os.environ.get("CHAT_HOST", "0.0.0.0")
    port = int(os.environ.get("CHAT_PORT", "9000"))
    server = ChatServer(host, port)
    await server.start()
    try:
        await server.serve_forever()
    finally:
        await server.stop()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
