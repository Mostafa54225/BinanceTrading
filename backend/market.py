import asyncio
import json
import time

import httpx
import pandas as pd
import websockets

from .download import frame
from .exchange import SPOT_REST_API_MARKET_URL, eligible, filters, liquidity
from .risk import equity
from .strategies import features, signal


async def stream(e):
    host = (
        "stream.testnet.binance.vision"
        if e.mode == "TESTNET"
        else "data-stream.binance.vision"
    )
    delay = 1
    while True:
        try:
            async with websockets.connect(
                f"wss://{host}/ws/!miniTicker@arr",
                open_timeout=12,
                ping_interval=20,
                max_size=2**23,
            ) as ws:
                while True:
                    data = json.loads(await asyncio.wait_for(ws.recv(), 15))
                    now = time.time()
                    for item in data:
                        s = item["s"]
                        if s.endswith("USDT") and abs(now - item["E"] / 1000) < 8:
                            e.prices[s] = (float(item["c"]), item["E"] / 1000)
                            e.feed = now
                    delay = 1
        except Exception as exc:
            e.feed = 0
            e.alert("WebSocket offline " + type(exc).__name__)
            await asyncio.sleep(delay)
            delay = min(60, delay * 2)


async def universe(e):
    await e.ex.clock()
    data = await e.ex.get("exchangeInfo", 20)
    e.rules = {m["symbol"]: filters(m) for m in data["symbols"] if eligible(m)}
    if not set(e.book["positions"]) <= set(e.rules):
        raise ValueError("suspended holding")
    e.metadata = time.time()


async def daily_history(e, s, days):
    """Testnet resets can truncate listings. Use public Spot only for warm-up and age."""
    if e.mode != "TESTNET" or len(days) >= 60:
        return days
    cached = e.daily_cache.get(s)
    if not cached or time.time() - cached[0] > 3600:
        await e.ex.pace(2)
        async with httpx.AsyncClient(
            base_url=SPOT_REST_API_MARKET_URL, timeout=10
        ) as client:
            rows = (
                (
                    await client.get(
                        "/api/v3/klines", params=dict(symbol=s, interval="1d", limit=91)
                    )
                )
                .raise_for_status()
                .json()
            )
        spot = frame([r for r in rows if r[6] < time.time() * 1000])
        e.daily_cache[s] = (time.time(), spot)
    else:
        spot = cached[1]
    if len(spot) < 60 or days.empty:
        return days
    return pd.concat([spot.loc[spot.index < days.index[0]], days])


async def analyze(e, s, btc, volume):
    plan = e.plan
    version = e.version
    q, f, h, four, d = await asyncio.gather(
        *(
            e.ex.candles(s, i, n)
            for i, n in (("15m", 40), ("5m", 100), ("1h", 500), ("4h", 60), ("1d", 90))
        )
    )
    d = await daily_history(e, s, d)
    if len(d) < 60 or len(h) < 250 or len(f) < 90:
        return
    t = int(time.time() // 3600) * 3600
    if h.index[-1].timestamp() != t - 3600 or h.index[
        -25:
    ].to_series().diff().max() > pd.Timedelta(hours=1):
        return
    x = await asyncio.to_thread(features, h, q, f, four, d, btc)
    if x.empty or x.index[-1].timestamp() != t:
        return
    row = x.iloc[-1]
    notional = equity(e.book) * plan.limits.asset
    book = liquidity(await e.ex.get("depth", 5, symbol=s, limit=100), notional)
    if (
        book["spread"] > plan.max_spread
        or book["depth"] < notional * 3
        or book["slip"] > plan.max_spread
        or row.vol > 8
        or abs(row.change) > 0.08
    ):
        return
    corr = 0.0
    for held in list(e.book["positions"]):
        if held == s:
            continue
        other = btc if held == "BTCUSDT" else await e.ex.candles(held, "1h", 100)
        c = h.close.pct_change().tail(72).corr(other.close.pct_change())
        corr = max(corr, abs(c) if pd.notna(c) else 1)
    names = set(plan.strategies)
    if s in e.book["positions"]:
        names.add(e.book["positions"][s]["strategy"])
    signals = [
        signal(row, n, s, plan, e.rules[s]["tick"], book["spread"], book["slip"])
        for n in sorted(names - {"Scalp", "ML"})
    ]
    if not signals:
        return
    best = max(signals, key=lambda a: (a["action"] == "BUY", a["score"]))
    entry = dict(
        **best,
        **book,
        volatility=float(row.volatility),
        momentum=float(row.roc),
        adx=float(row.adx),
        relative=float(row.relative),
        btc_corr=float(row.btc_corr),
        correlation=float(corr),
        quote_volume=volume,
        signals=signals,
        at=time.time(),
        bar=t,
    )
    if version != e.version:
        return
    entry["version"] = version
    e.scanner[s] = entry
    return entry


async def scan(e):
    cursor = 0
    while True:
        try:
            if time.time() - e.metadata > 1800:
                await universe(e)
            tickers = await e.ex.get("ticker/24hr", 80)
            volumes = {
                m["symbol"]: float(m["quoteVolume"])
                for m in tickers
                if m["symbol"] in e.rules
            }
            pairs = sorted(
                [
                    s
                    for s, v in volumes.items()
                    if v >= e.plan.min_volume
                    and (not e.plan.pairs or s in e.plan.pairs)
                ],
                key=volumes.get,
                reverse=True,
            )
            e.eligible = len(pairs)
            cursor = cursor % max(len(pairs), 1)
            batch = list(
                dict.fromkeys(
                    [*e.book["positions"], *pairs[cursor : cursor + e.cfg.scan_batch]]
                )
            )
            cursor += e.cfg.scan_batch
            btc = await e.ex.candles("BTCUSDT", "1h", 500)
            candidates = []
            for s in batch:
                try:
                    item = await analyze(e, s, btc, volumes.get(s, 0))
                    if item:
                        candidates.append(item)
                except (ValueError, IndexError):
                    continue
            e.scan_time = time.time()
            for item in sorted(candidates, key=lambda a: -a["score"]):
                async with e.lock:
                    await e.decide(item)
            await asyncio.sleep(15)
        except Exception as exc:
            e.alert("Scanner " + type(exc).__name__)
            await asyncio.sleep(30)
