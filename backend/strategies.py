"""All frame indices denote OPEN times until features(), whose output uses CLOSE times."""

import numpy as np
import pandas as pd
import talib as ta

from .config import Plan
from .risk import floor_step


def bars(df, rule):
    return (
        df.resample(rule, label="left", closed="left")
        .agg(dict(open="first", high="max", low="min", close="last", volume="sum"))
        .dropna()
    )


def features(hour, quarter, five, four, day, btc):
    x = hour.copy()
    x.index = x.index + pd.Timedelta(hours=1)
    c, h, low, v = (x[k].astype(float) for k in ("close", "high", "low", "volume"))
    for n in (20, 50, 200):
        x[f"ema{n}"] = ta.EMA(c, n)
    x["atr"] = ta.ATR(h, low, c, 14)
    x["adx"] = ta.ADX(h, low, c, 14)
    x["macd"] = ta.MACD(c)[2]
    x["rsi"] = ta.RSI(c)
    x["upper"], mid, x["lower"] = ta.BBANDS(c, 20, 2, 2)
    x["z"] = (c - mid) / c.rolling(20).std()
    x["support"] = low.rolling(20).min().shift()
    x["resistance"] = h.rolling(20).max().shift()
    x["range"] = (x.resistance - x.support) / c
    x["vol"] = v / v.rolling(20).mean().shift()
    x["accel"] = v / v.shift()
    x["roc"] = c.pct_change(12)
    x["change"] = c.pct_change()
    x["volatility"] = x.atr / c
    x["pull"] = (low <= x.ema20) & (c > x.ema20)
    x["strength"] = (c - low) / (h - low).replace(0, np.nan)
    x["vwap"] = (v * (c + h + low) / 3).rolling(24).sum() / v.rolling(24).sum()
    for label, source, interval, n in [
        ("fast", five, "5min", 3),
        ("short", quarter, "15min", 4),
        ("medium", four, "4h", 6),
        ("slow", day, "1D", 20),
    ]:
        moment = source.close.pct_change(n)
        moment.index = moment.index + pd.Timedelta(interval)
        x[label] = moment.reindex(
            x.index,
            method="ffill",
            tolerance=pd.Timedelta(interval) - pd.Timedelta(seconds=1),
        )
    benchmark = btc.close.reindex(hour.index)
    benchmark.index = x.index
    x["relative"] = x.roc - benchmark.pct_change(12)
    x["btc_corr"] = c.pct_change().rolling(72).corr(benchmark.pct_change())
    # Every rolling reference used for a crossing excludes the current hour.
    x["btc_week"] = benchmark.pct_change(168)
    x["prior_rsi"] = x.rsi.shift()
    x["oversold"] = x.rsi.shift().rolling(24).min()
    x["week_high"] = h.rolling(168).max().shift()
    x["new_high"] = (c > x.week_high) & (c.shift() <= x.week_high.shift())
    x["reclaimed"] = (c > x.ema20) & (c.shift() <= x.ema20.shift())
    x["prior_low"] = low.rolling(48).min().shift()
    x["regime"] = np.select(
        [
            x.change < -0.06,
            (x.vol > 8) | (x.change.abs() > 0.08),
            x.volatility > 0.04,
            (c < x.ema200) & (x.medium < 0),
            x.volatility < 0.002,
            (x.ema20 > x.ema50) & (c > x.ema200) & (x.adx > 25) & (x.slow > 0),
            (c > x.ema200) & (x.medium > 0),
        ],
        [
            "crash",
            "abnormal",
            "high volatility",
            "bearish",
            "low volatility",
            "strong bullish",
            "weak bullish",
        ],
        default="sideways",
    )
    return x.replace([np.inf, -np.inf], np.nan).dropna()


def trend(x):
    return (
        x.ema20 > x.ema50 > x.ema200
        and x.macd > 0
        and x.adx > 20
        and x.vol > 1
        and x.pull
        and x.fast > 0,
        x.close < x.ema50,
        "EMA pullback, MACD, ADX and volume",
    )


def reversion(x):
    return (
        x.rsi < 35
        and x.close < x.lower
        and x.z < -2
        and x.close < x.support + x.atr
        and x.volatility < 0.025,
        x.close >= min(x.ema20, x.resistance),
        "oversold near support, exit near mean or resistance",
    )


def breakout(x):
    return (
        x.range < 0.06
        and x.close > x.resistance + 0.1 * x.atr
        and x.vol > 1.5
        and x.strength > 0.75
        and x.short > 0,
        x.close < x.ema20,
        "20-bar consolidation, confirmed high-volume close",
    )


def momentum(x):
    return (
        x.roc > 0.015
        and x.relative >= 0
        and x.accel > 1.1
        and min(x.fast, x.short, x.medium, x.slow) > 0,
        x.roc < 0 or x.short < -0.01,
        "accelerating volume and positive relative momentum",
    )


def channel(x):
    return (
        x.new_high
        and x.vol >= 1.25
        and x.strength >= 0.65
        and x.ema50 > x.ema200
        and x.btc_week > 0
        and x.fast > 0
        and x.volatility < 0.03,
        x.close < x.ema200,
        "first weekly high with expanding volume and a rising BTC market",
    )


def reclaim(x):
    return (
        x.reclaimed
        and x.oversold < 42
        and x.close > x.ema200
        and x.slow > 0
        and x.btc_week > 0
        and x.fast > 0
        and x.volatility < 0.03,
        x.close < x.ema200 and x.medium < 0,
        "20-hour EMA recovery after a pullback in a positive monthly trend",
    )


def recovery(x):
    return (
        x.prior_rsi < 30 <= x.rsi
        and x.strength > 0.6
        and x.fast > 0
        and x.volatility < 0.03
        and x.btc_week > -0.1
        and x.close < x.ema20,
        x.rsi >= 65,
        "RSI recross after an oversold close, with short-term confirmation",
    )


def sweep(x):
    return (
        x.low < x.prior_low
        and x.close > x.prior_low
        and x.strength > 0.7
        and x.vol > 1.4
        and x.fast > 0
        and x.volatility < 0.03
        and x.btc_week > -0.1,
        x.rsi > 68,
        "rejection of a 48-hour low on high volume",
    )


# Use wider, slower exits on multi-day signals to reduce turnover.
SWING = {"Channel": 4.0, "Reclaim": 3.5, "Recovery": 2.5, "Sweep": 3.0}


def scalp(x):
    return (
        x.close > x.vwap
        and x.fast > 0
        and x.imbalance > 0.25
        and x.spread < 0.0004
        and x.fast > 2 * x.friction,
        x.close < x.vwap or x.imbalance < 0,
        "VWAP, measured imbalance and net impulse",
    )


def ml(x):
    return (
        x.probability > 0.60 and not x.drift,
        x.probability < 0.45 or x.drift,
        "chronological calibrated XGBoost forecast",
    )


RULES = {
    "Channel": channel,
    "Reclaim": reclaim,
    "Recovery": recovery,
    "Sweep": sweep,
    "Trend": trend,
    "Reversion": reversion,
    "Breakout": breakout,
    "Momentum": momentum,
    "Scalp": scalp,
    "ML": ml,
}
REGIMES = {
    "strong bullish": {
        "Trend",
        "Momentum",
        "Breakout",
        "ML",
        "Channel",
        "Reclaim",
        "Sweep",
    },
    "weak bullish": {
        "Trend",
        "Momentum",
        "ML",
        "Channel",
        "Reclaim",
        "Recovery",
        "Sweep",
    },
    "sideways": {
        "Reversion",
        "Breakout",
        "Scalp",
        "ML",
        "Recovery",
        "Sweep",
        "Reclaim",
        "Channel",
    },
    "low volatility": {"Breakout", "Scalp"},
}


def signal(
    x,
    name: str,
    symbol: str,
    plan: Plan,
    tick: float,
    spread=0.0002,
    slippage=None,
    adaptive=True,
):
    slippage = max(plan.slip, slippage or 0)
    price = float(x.close)
    cost = price * (2 * (plan.fee + slippage) + spread)
    allowed = not adaptive or name in REGIMES.get(x.regime, set())
    enter, leave, why = RULES[name](x)
    components = [
        min(1, x.adx / 35)
        if name not in ("Reversion", "Recovery", "Sweep")
        else min(1, abs(x.z) / 2.5),
        min(1, x.vol / 1.5),
        max(0, 1 - spread / plan.max_spread),
        min(1, abs(x.roc) / 0.02),
    ]
    score = round(sum(w * k for w, k in zip(plan.weights, components)), 2)
    action = (
        "SELL"
        if leave or x.regime in ("crash", "abnormal", "bearish", "high volatility")
        else "BUY"
        if enter and allowed and score >= plan.min_score
        else "HOLD"
    )
    stop = floor_step(price - max(SWING.get(name, 2) * x.atr, price * 0.006), tick)
    target = floor_step(
        price
        + cost
        + (price - stop + cost) * (plan.limits.rr + (0.65 if name in SWING else 0.15)),
        tick,
    )
    rr = (target - price - cost) / (price - stop + cost)
    return dict(
        symbol=symbol,
        strategy=name,
        action=action,
        entry=price,
        stop=stop,
        target=target,
        score=float(score),
        rr=float(rr),
        cost=cost,
        regime=x.regime,
        why=f"{action} | {why} | {x.regime}, rule={bool(enter)}, eligible={allowed}, score {score}/{plan.min_score}",
    )
