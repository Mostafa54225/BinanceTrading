"""Hourly read-only watch. Runs without any trading, database or Telegram credentials."""

import asyncio
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import httpx
import pandas as pd

from backend import stock_news

SOURCES = {
    "AAPL": ("Apple", "Nasdaq", "https://www.apple.com/newsroom/rss-feed.rss"),
    "NVDA": ("NVIDIA", "Nasdaq", "https://nvidianews.nvidia.com/releases.xml"),
    "005930": ("Samsung Electronics", "KRX", "https://news.samsung.com/global/feed"),
}
POSITIVE = re.compile(
    r"\b(record (?:quarterly |annual )?(?:profit|sales|revenue|earnings)|raises? (?:outlook|guidance|forecast|dividend)|(?:wins?|awarded|secures?)\b.{0,60}\bcontract|receives?.{0,40}\bapproval|(?:announces?|expands?|enters?|signs?)\b.{0,50}\b(?:partnership|collaboration|strategic agreement))\b",
    re.I,
)
NEGATIVE = re.compile(
    r"\b(denied|suspends?|terminat\w+|reject\w+|cuts?|lowers?|recall\w*|delays?|warns?|loss(?:es)?|declines?|investigat\w+)\b",
    re.I,
)
TARGET = Path("/watch/stock-watch.json")
SEED = Path("frontend/dist/stock-watch.json")


def parse_issuer(symbol, raw, now):
    company, exchange, source = SOURCES[symbol]
    if len(raw) > 3_000_000 or b"<!DOCTYPE" in raw.upper() or b"\x00" in raw:
        raise ValueError("Unexpected XML")
    root = ET.fromstring(raw)
    entries = root.findall("./channel/item") + root.findall("{*}entry")
    if not entries:
        raise ValueError("Publisher feed empty")
    result = []
    for item in entries:
        title = " ".join(item.findtext("{*}title", "").split())
        if (
            not title
            or len(title) > 300
            or not POSITIVE.search(title)
            or NEGATIVE.search(title)
        ):
            continue
        link = item.find("{*}link")
        if link is None:
            continue
        url = (link.get("href") or link.text or "").strip()
        dt = (
            item.findtext("pubDate")
            or item.findtext("{*}published")
            or item.findtext("{*}updated")
        )
        if not dt:
            continue
        when = (
            parsedate_to_datetime(dt)
            if item.findtext("pubDate")
            else datetime.fromisoformat(dt)
        )
        u = urlsplit(url)
        if (
            not when.tzinfo
            or not now - timedelta(days=7) <= when <= now
            or u.netloc != urlsplit(source).netloc
            or u.scheme != "https"
            or u.query
            or u.fragment
        ):
            continue
        result.append(
            dict(
                kind="headline",
                symbol=symbol,
                company=company,
                exchange=exchange,
                date=when.astimezone(UTC).date().isoformat(),
                source=company,
                url=url,
                title=title,
                detail="Issuer announcement selected by keyword. Open the original release for the terms.",
                arDetail="خبر من الشركة اختير بالكلمات المفتاحية. راجع الإفصاح الأصلي للتفاصيل.",
                risk="Financial impact and the market reaction are unconfirmed.",
                arRisk="لم يتم تأكيد الأثر المالي أو استجابة السوق.",
            )
        )
    return result


def positive_reactions(rows):
    for r in rows:
        if r["action"] != "BUY":
            continue
        ready = datetime.fromtimestamp(r["ready"], UTC)
        day = ready.date().isoformat()
        yield dict(
            kind="reaction",
            symbol=r["symbol"],
            company=r["symbol"],
            exchange="US",
            ready=ready.isoformat(),
            date=day,
            marketDate=day,
            source="SEC",
            url=r["url"],
            change=r["change"] * 100,
            excess=r["excess"] * 100,
            volume=r["volume_ratio"],
            priceUrl="https://finance.yahoo.com/quote/" + r["symbol"] + "/history/",
        )


def publish(path, old, additions, now, count, sec):
    if not count and sec != "ok":
        raise ValueError("No working news sources")
    cutoff = (now.date() - timedelta(days=89)).isoformat()
    items = {}
    for item in [*old["items"], *additions]:
        if cutoff <= item["date"] <= now.date().isoformat():
            items.setdefault(item["url"], item)
    doc = dict(
        checkedAt=now.isoformat(timespec="seconds"),
        coverage=dict(publishers=count, sec=sec),
        items=sorted(items.values(), key=lambda i: i["date"], reverse=True),
    )
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(doc, allow_nan=False, ensure_ascii=False), encoding="utf8"
    )
    tmp.replace(path)


async def refresh():
    old = json.loads((TARGET if TARGET.exists() else SEED).read_text(encoding="utf8"))
    now = datetime.now(UTC)
    count = 0
    additions = []
    async with httpx.AsyncClient(timeout=20) as http:
        for symbol, (_, _, source) in SOURCES.items():
            try:
                async with http.stream("GET", source) as response:
                    response.raise_for_status()
                    raw = bytearray()
                    async for data in response.aiter_bytes():
                        raw.extend(data)
                        if len(raw) > 3_000_000:
                            raise ValueError("Publisher feed too large")
                additions.extend(parse_issuer(symbol, bytes(raw), now))
                count += 1
            except Exception as exc:
                print(symbol, "feed unavailable", type(exc).__name__)
    contact = os.getenv("SEC_CONTACT")
    sec = "off"
    if contact:
        try:
            stocks, events = await asyncio.wait_for(
                stock_news.fetch(stock_news.ISSUERS, sec_contact=contact), 300
            )
            if stocks["SPY"].index[-1] < pd.Timestamp(now) - pd.Timedelta(days=6):
                raise ValueError("Quotes outdated")
            rows = stock_news.reactions(stocks, events, pd.Timestamp(now))
            additions.extend(positive_reactions(rows))
            sec = "ok"
        except Exception as exc:
            sec = "delayed"
            print("SEC or market data delayed", type(exc).__name__)
    publish(TARGET, old, additions, now, count, sec)
    print("Updated watchlist", count, "issuer feeds, earnings", sec)


async def run():
    while True:
        start = time.monotonic()
        try:
            await asyncio.wait_for(refresh(), timeout=480)
        except Exception as exc:
            print("Keeping prior snapshot", type(exc).__name__)
            await asyncio.sleep(900)
        else:
            await asyncio.sleep(max(1, 3600 - (time.monotonic() - start)))


if __name__ == "__main__":
    asyncio.run(run())
