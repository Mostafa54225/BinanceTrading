"""Exit unhealthy so Docker can restart the single engine and reacquire the DB lock."""

import signal
import subprocess
import sys
import urllib.request


def main():
    child = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
            "--no-access-log",
            "--no-proxy-headers",
        ]
    )
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True
        if child.poll() is None:
            child.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    missed = 0
    while not stopping and child.poll() is None:
        try:
            child.wait(timeout=30)
        except subprocess.TimeoutExpired:
            try:
                with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=6):
                    missed = 0
            except OSError:
                missed += 1
                if missed >= 3:
                    stop()
    try:
        sys.exit(child.wait(timeout=70))
    except subprocess.TimeoutExpired:
        child.kill()
        sys.exit(1)


if __name__ == "__main__":
    main()
