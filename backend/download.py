"""Fetch and verify Binance Vision monthly Spot candles, including inactive pairs."""

import argparse
import hashlib
import io
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

ROOT = "https://data.binance.vision/data/spot/monthly/klines"
COLUMNS = ["time", "open", "high", "low", "close", "volume"]


def frame(rows):
    df = pd.DataFrame([r[:6] for r in rows], columns=COLUMNS).astype(float)
    df.time = np.where(df.time > 1e14, df.time / 1000000, df.time / 1000)
    df.time = pd.to_datetime(df.time, unit="s", utc=True)
    return df.set_index("time")


def month(job):
    symbol, period = job
    name = f"{symbol}-5m-{period}.zip"
    path = Path("data") / name
    url = f"{ROOT}/{symbol}/5m/{name}"
    for attempt in range(4):
        try:
            if not path.exists():
                with httpx.Client(timeout=40) as c:
                    raw = c.get(url).raise_for_status().content
                    digest = c.get(url + ".CHECKSUM").raise_for_status().text.split()[0]
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise ValueError("checksum")
                path.write_bytes(raw)
                path.with_suffix(".sha256").write_text(digest)
            if (
                hashlib.sha256(path.read_bytes()).hexdigest()
                != path.with_suffix(".sha256").read_text()
            ):
                raise ValueError("invalid cached file")
            with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z:
                rows = pd.read_csv(
                    z.open(name.replace(".zip", ".csv")), header=None, usecols=range(6)
                )
            return frame(rows.to_numpy())
        except httpx.HTTPStatusError as err:
            if err.response.status_code == 404:
                print("Missing", name, flush=True)
                return None
            if attempt == 3:
                raise
        except httpx.TransportError:
            if attempt == 3:
                raise
        time.sleep(2**attempt)


def validate(df):
    if (
        df.empty
        or not df.index.is_monotonic_increasing
        or df.index.has_duplicates
        or not np.isfinite(df.values).all()
        or (df.low <= 0).any()
        or (df.volume < 0).any()
        or (df.high < df[["open", "low", "close"]].max(axis=1)).any()
        or (df.low > df[["open", "close"]].min(axis=1)).any()
    ):
        raise ValueError("Invalid OHLCV")
    gaps = df.index.to_series().diff().dropna()
    if (gaps < pd.Timedelta(minutes=5)).any():
        raise ValueError("Invalid interval")
    if (gaps > pd.Timedelta(minutes=5)).any():
        print(
            "Missing intervals",
            gaps[gaps > pd.Timedelta(minutes=5)].to_string()[:500],
            flush=True,
        )
    return df


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("symbols", nargs="+")
    parser.add_argument("--start", default="2022-01")
    parser.add_argument("--end", default="2026-11")
    args = parser.parse_args()
    Path("data").mkdir(exist_ok=True)
    for symbol in args.symbols:
        if not re.fullmatch("[A-Z0-9]{2,16}USDT", symbol):
            raise ValueError(symbol)
        with ThreadPoolExecutor(4) as pool:
            parts = list(
                pool.map(
                    month,
                    [
                        (symbol, p)
                        for p in pd.period_range(args.start, args.end, freq="M")
                    ],
                )
            )
        df = validate(pd.concat(parts))
        df.to_csv(f"data/{symbol}.csv")
        print(symbol, len(df), df.index.min(), df.index.max(), flush=True)


if __name__ == "__main__":
    main()
