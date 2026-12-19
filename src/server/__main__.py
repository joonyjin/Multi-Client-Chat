import asyncio
import logging
import os
import signal
import sys

from server.server import ChatServer

logger = logging.getLogger(__name__)


async def main() -> None:
    host = os.environ.get("CHAT_HOST", "0.0.0.0")
    port = int(os.environ.get("CHAT_PORT", "9000"))
    server = ChatServer(host, port)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    await server.start()
    await stop.wait()
    logger.info("shutting down")
    await server.stop()


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("CHAT_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    asyncio.run(main())
