"""Five-minute public Spot signals. Orders are handled only by the Testnet engine."""

import asyncio
import math
import time

import httpx
import numpy as np
import talib
from binance_common.constants import SPOT_REST_API_MARKET_URL

from . import active
from .exchange import liquidity
from .market import universe
from .storage import client_id

NAME = "Momentum 5m"
PERIOD = 300
MAX_AGE = 75
HISTORY = 100


def signal(rows, bar, plan, spread):
    """bar denotes the close in UTC seconds. Ignore any candle still forming."""
    closed = [r for r in rows if int(r[6]) < bar * 1000][-HISTORY:]
    if len(closed) != HISTORY:
        raise ValueError("Short history")
    for i, r in enumerate(closed):
        start = (bar - (HISTORY - i) * PERIOD) * 1000
        if int(r[0]) != start or int(r[6]) != start + PERIOD * 1000 - 1:
            raise ValueError("Stale or discontinuous candles")
    values = np.asarray([r[1:6] for r in closed], dtype=float)
    opening, high, low, close, volume = values.T
    if (
        not np.isfinite(values).all()
        or min(low) <= 0
        or min(volume) < 0
        or np.any(low > np.minimum(opening, close))
        or np.any(high < np.maximum(opening, close))
    ):
        raise ValueError("Invalid candles")
    fast = float(talib.EMA(close, 9)[-1])
    slow = float(talib.EMA(close, 21)[-1])
    rsi = float(talib.RSI(close, 14)[-1])
    price = float(close[-1])
    atr = float(talib.ATR(high, low, close, 14)[-1]) / price
    avg = float(volume[-21:-1].mean())
    ratio = float(volume[-1]) / avg if avg else 0.0
    if not all(math.isfinite(x) for x in (fast, slow, rsi, atr, ratio)):
        raise ValueError("Invalid indicator")
    checks = {
        "trend": price > fast > slow,
        "momentum": price > max(float(opening[-1]), float(close[-2])),
        "rsi": 50 <= rsi <= 73,
        "volume": ratio >= 0.7,
        "volatility": 0 < atr < 0.03,
    }
    # Same weight order as the plan: trend, relative volume, liquidity, momentum.
    # Recheck spread against the actual order book before entry.
    components = (
        min(1, max(0, (fast - slow) / max(atr * price, 1e-12))),
        min(1, ratio / 1.5),
        max(0, 1 - spread / plan.max_spread) if spread is not None else 0,
        min(1, max(0, (rsi - 45) / 15)),
    )
    score = round(sum(w * k for w, k in zip(plan.weights, components)), 2)
    failed = [key for key, ok in checks.items() if not ok]
    if score < plan.min_score:
        failed.append("score")
    if price < slow or fast < slow or rsi < 45:
        action, why = (
            "SELL",
            ", ".join(
                reason
                for reason, ok in [
                    ("Close below EMA21", price < slow),
                    ("EMA9 below EMA21", fast < slow),
                    ("RSI below 45", rsi < 45),
                ]
                if ok
            ),
        )
    elif failed:
        action, why = "HOLD", "Waiting for " + ", ".join(failed)
    else:
        action, why = (
            "BUY",
            "Rising close above EMA9 and EMA21 with RSI and volume confirmation",
        )
    return dict(
        strategy=NAME,
        action=action,
        why=why,
        score=score,
        bar=bar,
        entry=price,
        ema9=fast,
        ema21=slow,
        rsi=rsi,
        volume_ratio=ratio,
        volatility=atr,
        checks=checks,
        regime="weak bullish" if fast > slow else "bearish",
    )


async def fetch(client, symbol, bar, plan, spread):
    response = await client.get(
        "/api/v3/klines",
        params=dict(
            symbol=symbol, interval="5m", endTime=bar * 1000 - 1, limit=HISTORY
        ),
    )
    return signal(response.raise_for_status().json(), bar, plan, spread)


async def refresh(e, client, bar):
    """Use unsigned Spot candles and Testnet liquidity. Never substitute venues."""
    plan, version = e.plan, e.version
    model = e.state.get("active_model")
    tickers = await e.ex.get("ticker/24hr", 80)
    quotes = {r["symbol"]: r for r in tickers}
    pairs = list(dict.fromkeys([*e.book["positions"], *plan.pairs]))
    pairs = [s for s in pairs if s in e.rules]
    results = {}
    for s in pairs:
        cached = e.scanner.get(s)
        if cached and cached["version"] == version and cached["bar"] == bar:
            results[s] = cached
            continue
        try:
            quote = quotes[s]
            bid, ask = float(quote["bidPrice"]), float(quote["askPrice"])
            spread = ask / bid - 1 if 0 < bid <= ask else None
            if model:
                response = await client.get(
                    "/api/v3/klines",
                    params=dict(
                        symbol=s, interval="5m", endTime=bar * 1000 - 1, limit=1000
                    ),
                )
                held = e.book["positions"].get(s, {}).get("source")
                item = await asyncio.to_thread(
                    active.latest,
                    response.raise_for_status().json(),
                    bar,
                    model,
                    plan,
                    held,
                    e.book["positions"].get(s),
                    e.news if model == "news" else None,
                )
            else:
                item = await fetch(client, s, bar, plan, spread)
            volume = float(quote["quoteVolume"])
            if not math.isfinite(volume) or (
                spread is not None and not math.isfinite(spread)
            ):
                raise ValueError("Invalid Testnet ticker")
            results[s] = dict(
                item,
                symbol=s,
                version=version,
                at=time.time(),
                quote_volume=volume,
                spread=spread,
                signals=[{k: v for k, v in item.items() if k != "entry_checks"}],
            )
        except (
            httpx.HTTPError,
            KeyError,
            ValueError,
            IndexError,
            TypeError,
            OverflowError,
        ):
            continue
    if e.version != version or int(time.time() // PERIOD) * PERIOD != bar:
        return False
    e.eligible = len(pairs)
    e.scanner = results
    e.auto_note = ""
    if results:
        e.scan_time = time.time()
    else:
        e.alert("5m public candles unavailable")
    if set(e.book["positions"]) - set(results):
        e.alert("5m candle missing for open position")
    return len(results) == len(pairs) and bool(results)


async def decide(e, bar, order_plan):
    """Called under the engine lock. Reserve one decision before any signed order."""
    if (
        e.mode != "TESTNET"
        or e.ex.mode != "TESTNET"
        or e.observer
        or not e.auto
        or e.practice
        or e.state["status"] != "running"
        or not e.state.get("funded")
        or not e.broker.verified
        or time.time() - e.broker.last_sync > 60
        or e.store.failed
        or e.store.pending(e.mode)
        or e.state.get("auto_trade_bar", 0) >= bar
    ):
        return
    now = time.time()
    model = e.state.get("active_model")
    name = active.MODELS[model] if model else NAME
    if not 0 <= now - bar <= MAX_AGE:
        return
    rows = [
        v for v in e.scanner.values() if v["bar"] == bar and v["version"] == e.version
    ]
    if e.book["positions"]:
        e.auto_note = "Holding for a sell signal or protective exit"
        for row in rows:
            s = row["symbol"]
            p = e.book["positions"].get(s)
            if (
                p
                and p["strategy"] == name
                and row["strategy"] == name
                and row["action"] == "SELL"
                and e.fresh(s)
                and p.get("oco")
            ):
                e.state["auto_trade_bar"] = bar
                e.auto_note = f"{s} · exit requested. Check activity for fills."
                e.record(f"5m SELL signal {s} | {row['why']}")
                await e.close(s, "5m signal")
                return
        if (
            not e.state.get("cloud")
            or len(e.book["positions"]) >= e.plan.limits.slots
            or e.book["initial"] != active.CAPITAL
        ):
            return
    if e.stats.get(name, {}).get("suspended"):
        e.auto_note = "5m trading suspended by the performance monitor"
        return
    if e.guard():
        return
    e.auto_note = "No qualifying BUY this candle"
    for row in sorted(rows, key=lambda x: -x["score"]):
        s = row["symbol"]
        if (
            s in e.book["positions"]
            or row["action"] != "BUY"
            or row["strategy"] != name
        ):
            continue
        row["order_checks"] = {}
        e.auto_note = f"{s} · waiting for volume and a fresh Testnet quote"
        if (
            s not in e.plan.pairs
            or row["score"] < e.plan.min_score
            or row["quote_volume"] < e.plan.min_volume
            or not e.fresh(s)
        ):
            continue
        r = e.rules[s]
        e.auto_note = f"{s} · checking protective order support and liquidity"
        if not r["oco"] or not {"MARKET", "STOP_LOSS", "LIMIT_MAKER"} <= set(
            r["types"]
        ):
            continue
        try:
            depth = liquidity(
                await e.ex.get("depth", 5, symbol=s, limit=100), e.auto_amount
            )
        except ValueError:
            row["order_checks"]["book"] = False
            continue
        if e.guard() or not 0 <= time.time() - bar <= MAX_AGE:
            return
        e.auto_note = f"{s} · spread, depth or Spot/Testnet price gap outside limits"
        row["order_checks"].update(
            book=True,
            quote=e.fresh(s),
            quote_gap=abs(e.prices[s][0] / depth["ask"] - 1) if s in e.prices else None,
            spot_gap=abs(depth["ask"] / row["entry"] - 1),
            spread=depth["spread"],
            slip=depth["slip"],
            depth=depth["depth"],
        )
        if (
            not e.fresh(s)
            or abs(e.prices[s][0] / depth["ask"] - 1) > 0.003
            or abs(depth["ask"] / row["entry"] - 1) > 0.01
            or max(depth["spread"], depth["slip"]) > e.plan.max_spread
            or depth["depth"] < 3 * e.auto_amount
        ):
            continue
        if model:
            sig, q = active.testnet_order(e, row, depth, time.time())
        else:
            sig, q = order_plan(e, s, r, depth, time.time())
        if not q:
            row["order_checks"]["size"] = False
            e.auto_note = f"{s} · risk or exchange size limit"
            continue
        row["order_checks"]["size"] = True
        sig.update(
            strategy=name,
            regime=row["regime"],
            version=(f"active-v1-{model}-" if model else "spot-5m-v1-") + e.version,
            bar=bar,
            score=row["score"],
            why=row["why"],
        )
        cid = client_id(e.mode, name, s, bar, "BUY")
        e.state["auto_trade_bar"] = bar
        e.auto_note = f"{s} · buy requested. Check activity for fills."
        e.record(f"BUY {s} {cid} 5m | {row['why']}")
        try:
            await e.broker.enter(sig, q, cid)
            e.auto_note = (
                f"{s} · position protected"
                if s in e.book["positions"]
                else f"{s} · no fill"
            )
        except Exception:
            e.state["status"] = "emergency"
            e.record(f"CRITICAL {s} 5m entry or protection uncertain")
            raise
        return


async def run(e, order_plan):
    async with httpx.AsyncClient(
        base_url=SPOT_REST_API_MARKET_URL, timeout=6
    ) as client:
        last = None
        logged = None
        retry_at = 0
        while e.auto:
            try:
                if time.time() - e.metadata > 1800:
                    await universe(e)
                now = time.time()
                bar = int(now // PERIOD) * PERIOD
                if now - bar >= 2 and last != (bar, e.version) and now >= retry_at:
                    complete = await refresh(e, client, bar)
                    if complete or (now - bar > MAX_AGE and e.scanner):
                        last = (bar, e.version)
                    retry_at = 0 if complete else time.time() + 10
                    if (
                        e.scanner
                        and logged != (bar, e.version, len(e.scanner))
                        and all(
                            x["bar"] == bar and x["version"] == e.version
                            for x in e.scanner.values()
                        )
                    ):
                        logged = (bar, e.version, len(e.scanner))
                        e.record(
                            "5m Spot scan | "
                            + " ".join(
                                f"{s} {x['action']}" for s, x in e.scanner.items()
                            )
                        )
                elif now - e.scan_time > 90 and last == (bar, e.version):
                    # Keep the market watchdog independent of the five-minute cadence.
                    await e.ex.clock()
                    e.scan_time = time.time()
                if logged and logged[:2] == (bar, e.version) and now - bar <= MAX_AGE:
                    async with e.lock:
                        await decide(e, bar, order_plan)
            except Exception as exc:
                e.alert("5m scanner " + type(exc).__name__)
                await asyncio.sleep(8)
            await asyncio.sleep(3)
