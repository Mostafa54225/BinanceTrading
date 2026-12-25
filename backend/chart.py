"""Read-only chart feed. Never submit orders or modify scanner/strategy timeframes."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from typing import Literal

import httpx
import websockets
from binance_common.constants import (
    SPOT_REST_API_MARKET_URL,
    SPOT_REST_API_TESTNET_URL,
    SPOT_WS_STREAMS_MARKET_URL,
    SPOT_WS_STREAMS_TESTNET_URL,
)
from websockets.exceptions import WebSocketException

Source = Literal["spot", "testnet"]
HOSTS = {
    "spot": (SPOT_REST_API_MARKET_URL, SPOT_WS_STREAMS_MARKET_URL),
    "testnet": (SPOT_REST_API_TESTNET_URL, SPOT_WS_STREAMS_TESTNET_URL),
}
Interval = Literal[
    "1s",
    "1m",
    "3m",
    "5m",
    "15m",
    "30m",
    "1h",
    "2h",
    "4h",
    "6h",
    "8h",
    "12h",
    "1d",
    "3d",
    "1w",
    "1M",
]


def candle(start, opening, high, low, close):
    return dict(
        time=start // 1000,
        open=float(opening),
        high=float(high),
        low=float(low),
        close=float(close),
    )


async def snapshot(
    client: httpx.AsyncClient, symbol: str, interval: Interval, source: Source
):
    response = await client.get(
        HOSTS[source][0] + "/api/v3/klines",
        params=dict(symbol=symbol, interval=interval, limit=200),
    )
    rows = response.raise_for_status().json()
    return [candle(*row[:5]) for row in rows], (
        rows[-1][6] + 1
    ) // 1000 if rows else None


def event(kind: str, payload) -> str:
    return f"event: {kind}\ndata: {json.dumps(payload, allow_nan=False, separators=(',', ':'))}\n\n"


async def stream(
    client: httpx.AsyncClient,
    symbol: str,
    interval: Interval,
    active: Callable[[], bool],
    source: Source,
) -> AsyncIterator[str]:
    host = HOSTS[source][1]
    url = f"{host}/ws/{symbol.lower()}@kline_{interval}"
    try:
        # Subscribe first. The exchange buffers updates while REST loads the history.
        async with websockets.connect(
            url, open_timeout=6, close_timeout=1, max_size=65536
        ) as socket:
            rows, next_open = await snapshot(client, symbol, interval, source)
            if not rows or not active():
                return
            yield event("snapshot", rows)
            latest = rows[-1]["time"]
            last_event = 0
            while active():
                msg = json.loads(await asyncio.wait_for(socket.recv(), 12))
                if not active():
                    return
                k = msg.get("k")
                if not k or msg.get("s") != symbol or k.get("i") != interval:
                    continue
                stamp = msg["E"]
                if abs(time.time() * 1000 - stamp) > 12000:
                    return
                if stamp <= last_event or k["t"] // 1000 < latest:
                    continue
                bar = candle(k["t"], k["o"], k["h"], k["l"], k["c"])
                # A skipped close after a network stall needs a fresh authoritative snapshot.
                if bar["time"] > latest and bar["time"] != next_open:
                    rows, next_open = await snapshot(client, symbol, interval, source)
                    if not rows or not active():
                        return
                    latest = rows[-1]["time"]
                    yield event("snapshot", rows)
                    if bar["time"] < latest:
                        continue
                    if bar["time"] > latest and bar["time"] != next_open:
                        return
                latest = bar["time"]
                next_open = (k["T"] + 1) // 1000
                last_event = stamp
                yield event("candle", dict(bar=bar, at=stamp))
    except (
        OSError,
        TimeoutError,
        httpx.HTTPError,
        WebSocketException,
        KeyError,
        ValueError,
        TypeError,
    ):
        # End the stream. The UI polls REST while reconnecting and backfills on reconnect.
        return
