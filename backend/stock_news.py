"""Read-only filing and daily price data. No credentials, account or order methods."""

import asyncio
import time
from datetime import UTC, datetime

import httpx
import numpy as np
import pandas as pd

ISSUERS = dict(
    AAPL=320193,
    MSFT=789019,
    AMZN=1018724,
    GOOGL=1652044,
    META=1326801,
    NVDA=1045810,
    AMD=2488,
    INTC=50863,
    AVGO=1730168,
    TSLA=1318605,
    NFLX=1065280,
    CRM=1108524,
    PLTR=1321655,
    UBER=1543151,
    COIN=1679788,
    MSTR=1050446,
    SOFI=1818874,
    DIS=1744489,
    BA=12927,
    JPM=19617,
    V=1403161,
    MA=1141391,
    WMT=104169,
    COST=909832,
    HD=354950,
    NKE=320187,
    KO=21344,
    CVX=93410,
    JNJ=200406,
    LLY=59478,
)


def filings(symbol, doc):
    cik = ISSUERS[symbol]
    if int(doc["cik"]) != cik or symbol not in doc["tickers"]:
        raise ValueError(f"Unexpected issuer for {symbol}")
    rows = doc["filings"]["recent"]
    result = []
    for form, items, ts, acc in zip(
        *(rows[k] for k in ("form", "items", "acceptanceDateTime", "accessionNumber")),
        strict=True,
    ):
        if form != "8-K" or "2.02" not in items.split(","):
            continue
        when = datetime.fromisoformat(ts)
        if when.tzinfo is None:
            raise ValueError("Missing acceptance time zone")
        result.append(
            dict(
                symbol=symbol,
                accepted=when.astimezone(UTC).isoformat(),
                accession=acc,
                url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{acc}-index.html",
            )
        )
    return result


def prices(symbol, doc):
    chart = doc["chart"]["result"][0]
    if chart["meta"]["symbol"] != symbol or chart["meta"]["currency"] != "USD":
        raise ValueError(f"Unexpected USD market for {symbol}")
    q = chart["indicators"]["quote"][0]
    df = pd.DataFrame(
        {k: q[k] for k in ("open", "close", "volume")},
        index=pd.to_datetime(chart["timestamp"], unit="s", utc=True),
    )
    if (
        df.empty
        or not df.index.is_monotonic_increasing
        or df.index.normalize().has_duplicates
        or not np.isfinite(df.values).all()
        or (df[["open", "close"]] <= 0).any().any()
        or (df.volume < 0).any()
    ):
        raise ValueError(f"Invalid daily data for {symbol}")
    df.index.name = "session"
    return df


async def fetch(symbols, period="3mo", benchmark=True, *, sec_contact=None):
    async with httpx.AsyncClient(
        timeout=18,
        headers={
            "User-Agent": "MeridianSpot research client (local backtest, read only)"
        },
    ) as client:

        async def get(url):
            for attempt in range(3):
                try:
                    headers = {}
                    if sec_contact and url.startswith("https://data.sec.gov/"):
                        headers["User-Agent"] = f"MeridianSpot research {sec_contact}"
                    response = await client.get(url, headers=headers)
                    return response.raise_for_status().json()
                except (httpx.HTTPError, ValueError):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2 ** (attempt + 1))

        stocks = {}
        events = []
        for s in ["SPY", *symbols] if benchmark else symbols:
            if s != "SPY":
                cik = ISSUERS[s]
                doc = await get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
                events.extend(filings(s, doc))
                if period == "5y":
                    for part in doc["filings"]["files"]:
                        if part["filingTo"] < "2024-12-01":
                            continue
                        name = part["name"]
                        if (
                            not name.startswith(f"CIK{cik:010d}-submissions-")
                            or "/" in name
                        ):
                            raise ValueError("Invalid archive reference")
                        await asyncio.sleep(0.25)
                        older = await get("https://data.sec.gov/submissions/" + name)
                        events.extend(filings(s, dict(doc, filings={"recent": older})))
            stocks[s] = prices(
                s,
                await get(
                    f"https://query1.finance.yahoo.com/v8/finance/chart/{s}?interval=1d&range={period}"
                ),
            )
            await asyncio.sleep(0.2)
        return stocks, events


def classify(change, excess, volume):
    if volume >= 1.25 and change > 0 and excess >= 0.015:
        return "BUY"
    if volume >= 1.25 and change < 0 and excess <= -0.015:
        return "SELL"
    return "HOLD"


def reactions(stocks, events, asof):
    """Observe the first full trading day after filing, including 15m dissemination."""
    market = stocks["SPY"]
    idx = market.index
    sessions = idx.normalize()
    returns = market.close.pct_change(fill_method=None)
    indicators = {}
    for symbol, stock in stocks.items():
        if not stock.index.normalize().equals(sessions):
            raise ValueError(f"Incomplete trading sessions for {symbol}")
        indicators[symbol] = (
            stock.close.pct_change(fill_method=None),
            stock.volume / stock.volume.shift().rolling(20).mean(),
        )
    seen = set()
    rows = []
    for event in sorted(events, key=lambda v: v["accepted"]):
        s = event["symbol"]
        accepted = pd.Timestamp(event["accepted"])
        i = idx.searchsorted(accepted + pd.Timedelta(minutes=15))
        if i < 20 or i >= len(idx) or (s, i) in seen:
            continue
        ready = sessions[i] + pd.Timedelta(hours=22, minutes=30)
        if ready > asof or ready - accepted > pd.Timedelta(days=6):
            continue
        seen.add((s, i))
        change = float(indicators[s][0].iat[i])
        excess = change - float(returns.iat[i])
        volume = float(indicators[s][1].iat[i])
        if not np.isfinite([change, excess, volume]).all():
            raise ValueError("Invalid reaction data")
        rows.append(
            dict(
                event,
                ready=int(ready.timestamp()),
                action=classify(change, excess, volume),
                change=change,
                excess=excess,
                volume_ratio=volume,
            )
        )
    return rows


def votes(rows):
    result = {}
    for event in rows:
        value = {"BUY": 1, "SELL": -1, "HOLD": 0}[event["action"]]
        t = event["ready"]
        result[t] = result.get(t, 0) + value
    return result


def bucket(t):
    return int((t - 81000) // 86400) * 86400 + 81000


def direction(net):
    return "BUY" if net > 0 else "SELL" if net < 0 else "HOLD"


async def snapshot(t):
    stocks, events = await fetch(ISSUERS)
    rows = reactions(stocks, events, pd.Timestamp(t, unit="s", tz="UTC"))
    latest = [r for r in rows if r["ready"] == bucket(t)]
    return dict(
        ready=bucket(t),
        action=direction(votes(latest).get(bucket(t), 0)),
        events=latest,
        recent=sorted(
            (r for r in rows if r["ready"] < bucket(t)), key=lambda r: -r["ready"]
        )[:5],
    )


def vote_at(snapshot, bar):
    if (
        not snapshot
        or snapshot.get("ready") != bucket(bar)
        or snapshot.get("observed", 0) > bar
    ):
        return "HOLD"
    return snapshot["action"]


def gate(item, held, signal):
    """Only existing technical buys can pass. Protective sells remain independent."""
    if held and signal == "SELL":
        item.update(action="SELL", why="Negative US earnings reaction")
    elif item["action"] == "BUY" and signal != "BUY":
        item.update(action="HOLD", why="Waiting for positive US earnings reaction")
    elif item["action"] == "BUY":
        item["why"] = "Positive US earnings reaction and " + item["why"]
    item["news_vote"] = signal
    return item


async def watch(engine):
    """Stay independent of the price watchdog. Invalid or unavailable data blocks buys."""
    retry = 0
    while True:
        now = time.time()
        if (
            engine.mode == "TESTNET"
            and engine.state.get("active_model") == "news"
            and engine.news.get("ready") != bucket(now)
            and now >= retry
        ):
            try:
                update = await asyncio.wait_for(snapshot(now), timeout=240)
                update["observed"] = time.time()
                if update["ready"] == bucket(time.time()):
                    engine.news = update
            except Exception:
                engine.news = {"error": True}
                retry = time.time() + 900
        await asyncio.sleep(5)
