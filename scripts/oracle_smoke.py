"""Check the native libraries inside the actual Linux image without network access."""

import platform
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
import talib
from argon2 import PasswordHasher

from backend.active import signals
from backend.cloud import CloudSettings
from backend.main import create_app
from scripts.cloud_news import SOURCES


def main():
    arch = platform.machine()
    assert arch.lower() in {"aarch64", "x86_64", "amd64", "arm64"}
    assert psycopg.__version__ and SOURCES
    assert Path("frontend/dist/index.html").is_file()
    assert Path("frontend/dist/stock-watch.json").is_file()
    ph = PasswordHasher()
    assert ph.verify(ph.hash("smoke-test"), "smoke-test")
    close = np.arange(1000, dtype=float) + 100
    assert talib.SMA(close, timeperiod=3)[-1] == close[-2]
    frame = pd.DataFrame(
        dict(open=close, close=close, high=close + 1, low=close - 1, volume=100),
        index=pd.date_range("2026-01-01", periods=len(close), freq="5min", tz="UTC"),
    )
    assert len(signals(frame)) == 1000
    cfg = CloudSettings(_env_file=None, cloud_observe=True)
    assert create_app(cfg) and cfg.capital == 1000 and cfg.mode == "TESTNET"
    print("Image self-test passed", arch)


if __name__ == "__main__":
    main()
