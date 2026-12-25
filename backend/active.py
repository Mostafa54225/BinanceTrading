"""Closed-bar rules shared by offline research and the optional Spot Testnet scanner."""

import numpy as np
import pandas as pd

from . import combined, profiles, stock_news
from .download import frame, validate
from .risk import check, floor_step, portfolio, size
from .strategies import bars

CAPITAL = 1000.0
ORDER_CAP = 100.0
VOLUME = 2_000_000
MODELS = {
    "channel": "Channel 15m + 1h",
    "momentum": "Momentum 5m + 15m",
    "rsi": "RSI recovery 15m",
    "pullback": "Trend pullback 1h",
    "adaptive": "Adaptive multi-timeframe",
}
SOURCES = ("channel", "momentum", "rsi", "pullback")
MODELS["combined"] = "Channel + Trend Pullback"
MODELS["news"] = "Earnings + Channel / Pullback"
MODELS.update(profiles.PROFILES)
REASONS = {
    **profiles.REASONS,
    "combined": "Trend regime with confirmed channel or pullback",
    "channel": "15m close above the prior 24h high with rising hourly trend and volume",
    "momentum": "5m impulse with rising 15m trend and above-average volume",
    "rsi": "15m RSI recovered above 30 outside a steep downtrend",
    "pullback": "Hourly uptrend reclaimed its 20-hour average after a pullback",
}


def indicators(df, minutes):
    f = bars(df, f"{minutes}min") if minutes != 5 else df.copy()
    f.index = f.index + pd.Timedelta(minutes=minutes)
    c = f.close
    change = c.diff()
    # Cutler's RSI uses a finite window so restart and replay have identical history.
    f["rsi"] = (
        100
        * change.clip(lower=0).rolling(14).sum()
        / change.abs().rolling(14).sum().replace(0, np.nan)
    )
    f["atr"] = (
        (np.maximum(f.high, c.shift()) - np.minimum(f.low, c.shift()))
        .rolling(14)
        .mean()
    )
    f["fast"] = c.rolling(9).mean()
    f["mid"] = c.rolling(20).mean()
    f["slow"] = c.rolling(50).mean()
    f["ratio"] = f.volume / f.volume.shift().rolling(20).mean().replace(0, np.nan)
    f["rise"] = f.mid > f.mid.shift(3)
    return f


def signals(df, diagnostics=None):
    """Return five-minute close-indexed flags. Resampled rows appear only at their close."""
    m = indicators(df, 5)
    q = indicators(df, 15)
    h = indicators(df, 60)
    q["ceiling"] = q.high.shift().rolling(96).max()
    q["prior_inside"] = q.close.shift() <= q.ceiling.shift()
    h["prior_below"] = h.close.shift() <= h.mid.shift()
    q["breakout"] = (q.close > q.ceiling) & q.prior_inside
    q["recover"] = (q.rsi.shift() < 30) & (q.rsi >= 30) & (q.close > q.open)
    h["reclaim"] = (
        (h.low <= h.mid) & (h.close > h.mid) & (h.close > h.open) & h.prior_below
    )
    q = q.reindex(m.index, method="ffill")
    h = h.reindex(m.index, method="ffill")
    for table, keys in ((q, ("rise", "breakout", "recover")), (h, ("rise", "reclaim"))):
        for key in keys:
            table[key] = table[key].eq(True)
    quarter = m.index.minute % 15 == 0
    hour = m.index.minute == 0
    up = (h.mid > h.slow) & h.rise & (h.close > h.mid)
    falling = (h.close < h.slow) & (h.mid < h.slow) & ~h.rise
    quiet = (h.mid / h.slow - 1).abs() < 0.012
    crash = (m.close.pct_change(3) < -0.04) | (h.atr / h.close > 0.045)
    out = pd.DataFrame(index=m.index)
    out["price"] = m.close
    # Historical OHLCV-only research frames lack the Binance quote field.
    turnover = m.quote_volume if "quote_volume" in m else m.volume * m.close
    out["volume"] = turnover.rolling(288).sum()
    out["regime"] = np.select(
        [crash, up, falling, quiet],
        ["high volatility", "bullish", "bearish", "range"],
        default="mixed",
    )
    ready = (h.slow > 0) & (q.atr > 0) & (m.atr > 0) & ~crash
    impulse = (
        (m.close > m.high.shift().rolling(12).max())
        & (m.close > m.open)
        & (m.fast > m.mid)
    )
    entries = {
        "channel": quarter & q.breakout & up & (q.ratio >= 1.25),
        "momentum": impulse
        & (m.ratio >= 1.5)
        & m.rsi.between(55, 78)
        & (q.fast > q.mid)
        & q.rise
        & ~falling,
        "rsi": quarter
        & q.recover
        & (q.ratio >= 0.7)
        & (h.close > h.slow * 0.95)
        & ~falling,
        "pullback": hour & h.reclaim & up & (h.rsi > 50) & (h.ratio >= 0.7),
    }
    exits = {
        "channel": quarter & (q.close < q.mid),
        "momentum": (m.close < m.mid) | (q.fast < q.mid),
        "rsi": quarter & ((q.rsi >= 60) | (q.rsi < 25)),
        "pullback": hour & ((h.close < h.slow) | ~h.rise),
    }
    gaps = {
        "channel": 3 * q.atr,
        "momentum": 3 * m.atr,
        "rsi": 2.5 * q.atr,
        "pullback": 2 * h.atr,
    }
    for name in SOURCES:
        source = {"channel": q, "momentum": m, "rsi": q, "pullback": h}[name]
        out[name + "_gap"] = np.maximum(gaps[name], m.close * 0.012)
        out[name + "_score"] = (
            (
                40
                + 25 * (source.ratio / 2).clip(0, 1)
                + 20
                * (
                    (source.close - source.low)
                    / (source.high - source.low).replace(0, np.nan)
                ).clip(0, 1)
                + 15 * (1 - (h.atr / h.close) / 0.045).clip(0, 1)
            )
            .fillna(0)
            .round(2)
        )
        leave = exits[name] | crash
        out[name + "_exit"] = leave
        out[name] = ready & entries[name] & ~leave
    # An adaptive position keeps the exit rule of the strategy that opened it.
    out["adaptive_source"] = np.select(
        [
            up & out.channel,
            up & out.pullback,
            up & out.momentum,
            quiet & ~falling & out.rsi,
        ],
        ["channel", "pullback", "momentum", "rsi"],
        default="",
    )
    out["adaptive"] = out.adaptive_source != ""
    combined.enrich(out, m, q, h)
    profiles.enrich(out, m, q, h)
    if diagnostics is not None:
        diagnostics.update(combined.explain(out, m, q, h))
    return out


def order(
    book,
    symbol,
    model,
    source,
    quote,
    gap,
    spread,
    slip,
    plan,
    rules,
    now,
    capacity,
    *,
    reward=2.5,
):
    """Size from the shared ledger, including a fee reserve for the protective sell."""
    cost = quote * (2 * (plan.fee + slip) + spread)
    stop = floor_step(quote - gap, rules["tick"])
    target = floor_step(quote + cost + reward * (quote - stop + cost), rules["tick"])
    sig = dict(
        symbol=symbol,
        strategy=MODELS[model],
        source=source,
        action="BUY",
        entry=quote,
        stop=stop,
        target=target,
        cost=cost,
        rr=(target - quote - cost) / (quote - stop + cost),
    )
    if (model in ("combined", "news") or source == "combined") and (
        not combined.cost_ok(gap, cost)
        or source not in ("channel", "pullback", "combined")
    ):
        return sig, 0
    if (
        not rules["min_price"] <= stop < quote < target <= rules["max_price"]
        or spread > plan.max_spread
        or not rules["oco"]
        or not {"MARKET", "LIMIT_MAKER", "STOP_LOSS"} <= set(rules["types"])
    ):
        return sig, 0
    q = size(book, sig, plan.limits, rules, now, capacity=capacity)
    covered = floor_step(q * (1 - plan.fee), rules["step"])
    if (
        covered < rules["min_qty"]
        or covered * stop < rules["min_value"]
        or q * target > rules["max_value"]
    ):
        return sig, 0
    return sig, q


def latest(rows, bar, model, plan, held_source=None, position=None, news=None):
    if model == "news":
        item = latest(rows, bar, "combined", plan, held_source, position)
        item["strategy"] = MODELS["news"]
        return stock_news.gate(item, bool(held_source), stock_news.vote_at(news, bar))
    if len(rows) != 1000 or any(
        int(r[0]) != (bar - (1000 - i) * 300) * 1000 or int(r[6]) != int(r[0]) + 299999
        for i, r in enumerate(rows)
    ):
        raise ValueError("Missing or stale 5m history")
    df = validate(frame(rows))
    # Spot kline field 7 is the USDT actually traded in this candle.
    if any(len(row) < 8 or row[7] is None for row in rows):
        raise ValueError("Missing Spot quote volume")
    turnover = np.asarray([row[7] for row in rows], dtype=float)
    if not np.isfinite(turnover).all() or (turnover < 0).any():
        raise ValueError("Invalid Spot quote volume")
    df["quote_volume"] = turnover
    diagnostics = {} if model == "combined" else None
    x = signals(df, diagnostics).iloc[-1]
    source = held_source or (
        x[model + "_source"] if model in ("adaptive", "combined", "hybrid") else model
    )
    rule = "combined" if model == "combined" else source
    score = float(x[rule + "_score"]) if rule else 0.0
    cutoff = (
        max(plan.min_score, combined.TESTNET_SCORE)
        if model == "combined"
        else plan.min_score
    )
    action = "HOLD"
    why = "Waiting for " + MODELS[model] + " conditions"
    if model == "combined" and not held_source and not x.combined:
        source = ""
        if x.volume < max(VOLUME, plan.min_volume):
            why = "Insufficient 24h Spot volume"
        elif bar % 900:
            why = "Channel requires a 15m close. Pullback requires an hourly close."
        elif not diagnostics["common"]["trend"]:
            why = "Hourly trend is not bullish"
        elif not (diagnostics["channel_ready"] or diagnostics["pullback_ready"]):
            why = "Neither breakout nor pullback confirmed"
        else:
            why = "Volatility, trend strength or stop distance outside limits"
    if (
        rule == "combined"
        and position
        and combined.profit_exit(position, bar, x.price, x.rolling_high, x.trail_gap)
    ):
        action, why = "SELL", "Profit retracement after a strong move"
    elif position and rule == "grid" and profiles.next_rung(position, x.price):
        action, why = "SELL", "Next grid level reached"
    elif held_source and x[rule + "_exit"]:
        action, why = "SELL", MODELS[rule] + " exit or volatility stop"
    elif held_source:
        why = "Holding until " + MODELS[rule] + " exit or protective order"
    elif model == "combined" and x.combined and score < cutoff:
        why = f"Signal score below {cutoff:g}"
    elif x[model] and score >= cutoff:
        if x.volume >= max(VOLUME, plan.min_volume):
            action, why = "BUY", REASONS[source]
        else:
            why = "Insufficient 24h Spot volume"
    return dict(
        strategy=MODELS[model],
        source=source,
        action=action,
        why=why,
        bar=bar,
        score=score,
        entry=float(x.price),
        regime=x.regime,
        spot_volume=float(x.volume),
        capacity=float(df.volume.iloc[-1]) * 0.001,
        gap=float(x[rule + "_gap"]) if rule else 0.0,
        reward=float(x.reward_multiple) if rule == "combined" else 2.5,
        cutoff=cutoff,
        entry_checks=diagnostics,
    )


def budget(e, now):
    """Track the shared experiment separately from the reconciled Testnet wallet."""
    if "active_budget" not in e.state:
        e.state["active_budget"] = portfolio(e.book["initial"])
    b = e.state["active_budget"]
    b["cash"] = b["initial"] + sum(
        p["net"] for p in e.book["closed"] if p["strategy"] in MODELS.values()
    )
    for p in e.book["positions"].values():
        if p["strategy"] in MODELS.values():
            b["cash"] += p["net"] + p["qty"] * (p["mark"] - p["basis"])
    check(b, now, e.plan.limits)
    return b


def testnet_order(e, row, depth, now):
    if (
        e.mode != "TESTNET"
        or e.ex.mode != "TESTNET"
        or e.observer
        or row["symbol"] in e.book["positions"]
        or len(e.book["positions"]) >= e.plan.limits.slots
    ):
        raise ValueError("Testnet only, available slot required")
    s = row["symbol"]
    model = e.state["active_model"]
    if model == "news" and (
        row.get("news_vote") != "BUY"
        or stock_news.vote_at(e.news, row["bar"]) != "BUY"
        or stock_news.vote_at(e.news, now) != "BUY"
    ):
        return {}, 0
    if row["strategy"] != MODELS[model] or row["source"] not in (
        *SOURCES,
        *profiles.LEGS,
        "combined",
    ):
        raise ValueError("Stale strategy")
    slip = max(
        e.plan.slip, depth["slip"], 0.001 if row["spot_volume"] < 10_000_000 else 0
    )
    px = depth["ask"] * (1 + slip)
    cap = min(
        e.auto_amount,
        e.broker.free.get("USDT", 0) / (1 + e.plan.fee),
        depth["depth"] * 0.1,
    )
    sig, q = order(
        budget(e, now),
        s,
        model,
        row["source"],
        px,
        row["gap"],
        depth["spread"],
        slip,
        e.plan,
        e.rules[s],
        now,
        min(row["capacity"], cap / px),
        reward=row.get("reward", 2.5),
    )
    # The full wallet must independently pass every account and exchange limit.
    if "order_checks" in row:
        rules = e.rules[s]
        row["order_checks"].update(
            cost=sig["cost"] / row["gap"] if row["gap"] > 0 else None,
            prices=rules["min_price"]
            <= sig["stop"]
            < px
            < sig["target"]
            <= rules["max_price"],
            reward=sig["rr"],
            capacity=cap,
            experiment=bool(q),
        )
    if q and size(e.book, sig, e.plan.limits, e.rules[s], now, capacity=q) < q:
        q = 0
    return sig, q
