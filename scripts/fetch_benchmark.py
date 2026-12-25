"""Download checksum-verified public Spot archives for the offline study."""

import json
from pathlib import Path

from backend.download import month

if __name__ == "__main__":
    Path("data").mkdir(exist_ok=True)
    for pair in json.loads(Path("research/rules.json").read_text()):
        for number in range(5, 12):
            period = f"2026-{number:02}"
            if month((pair, period)) is None:
                raise RuntimeError(f"Missing {pair} {period}")
        print(pair, flush=True)
