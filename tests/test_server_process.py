import os
import signal
import socket
import subprocess
import sys
import time


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_server_process_exits_cleanly_on_sigterm():
    port = free_port()
    env = {**os.environ, "CHAT_HOST": "127.0.0.1", "CHAT_PORT": str(port)}
    proc = subprocess.Popen([sys.executable, "-m", "server"], env=env)
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise AssertionError("server did not start in time") from None
                time.sleep(0.05)

        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
