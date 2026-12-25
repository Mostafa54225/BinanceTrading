"""Channel and trend pullback, using completed candles exclusively."""

import numpy as np

THRESHOLDS = (65, 75, 85)
# For the selectable Testnet profile. Walk-forward training never reads this value.
TESTNET_SCORE = 65


def enrich(out, m, q, h):
    quarter = m.index.minute % 15 == 0
    hourly = m.index.minute == 0
    strength = (q.close - q.low) / (q.high - q.low).replace(0, np.nan)
    # q and h have already been forward aligned to closed 5m timestamps.
    healthy = (
        (out.regime == "bullish")
        & (h.fast > h.mid)
        & h.rsi.between(50, 78)
        & (h.atr / h.close < 0.032)
    )
    liquid = out.volume >= 2_000_000
    breakout = (
        out.channel
        & (q.ratio >= 1.5)
        & (strength >= 0.7)
        & (q.close <= q.ceiling + 1.5 * q.atr)
    )
    reclaim = out.pullback & (h.ratio >= 1.05) & (q.ratio >= 1.0) & (strength >= 0.55)
    out["combined_source"] = np.where(reclaim, "pullback", "channel")
    out["combined_score"] = np.where(reclaim, out.pullback_score, out.channel_score)
    # The stop must cover recent support and normal noise. Reject oversized gaps.
    support = m.low.rolling(12).min() - 0.25 * q.atr
    gap = np.maximum.reduce(
        [m.close - support, 2.4 * q.atr, 1.2 * h.atr, 0.012 * m.close]
    )
    out["combined_gap"] = gap
    out["combined"] = healthy & liquid & (breakout | reclaim) & (gap / m.close <= 0.06)
    out["combined_exit"] = (
        (out.regime == "high volatility")
        | (hourly & ((h.close < h.mid) | ~h.rise))
        | (quarter & (q.close < q.slow) & (q.fast < q.mid))
    )
    out["combined"] &= ~out.combined_exit
    out["reward_multiple"] = np.where(
        (h.mid / h.slow > 1.02) & (q.ratio >= 1.5), 3.5, 2.5
    )
    out["rolling_high"] = m.high.rolling(12).max()
    out["trail_gap"] = 1.8 * q.atr


def explain(out, m, q, h):
    """Summarize the exact closed bars used by enrich. Never send NaN to JSON."""
    x, f, a, b = (table.iloc[-1] for table in (out, m, q, h))
    minute = m.index[-1].minute
    strength = (a.close - a.low) / (a.high - a.low) if a.high > a.low else np.nan
    common = dict(
        history=b.slow > 0 and a.atr > 0 and f.atr > 0,
        trend=b.mid > b.slow and b.rise and b.close > b.mid,
        rising=b.fast > b.mid,
        rsi=50 <= b.rsi <= 78,
        volatility=b.atr / b.close < 0.032,
        stable=f.close / m.close.iloc[-4] - 1 >= -0.04,
        gap=x.combined_gap / f.close <= 0.06,
        neutral=not x.combined_exit,
    )
    channel = dict(
        quarter=minute % 15 == 0,
        ceiling=a.close > a.ceiling,
        prior=a.prior_inside,
        volume15=a.ratio >= 1.5,
        strength70=strength >= 0.7,
        distance=a.close <= a.ceiling + 1.5 * a.atr,
        support=a.close >= a.mid,
    )
    pullback = dict(
        hour=minute == 0,
        touch=b.low <= b.mid,
        above=b.close > b.mid,
        green=b.close > b.open,
        previous=b.prior_below,
        momentum=b.rsi > 50,
        volume60=b.ratio >= 1.05,
        confirm=a.ratio >= 1,
        strength55=strength >= 0.55,
    )
    result = {
        key: {k: bool(v) for k, v in group.items()}
        for key, group in (
            ("common", common),
            ("channel", channel),
            ("pullback", pullback),
        )
    }
    result.update(
        channel_ready=all(channel.values()), pullback_ready=all(pullback.values())
    )
    values = dict(
        rsi=b.rsi,
        volatility=100 * b.atr / b.close,
        gap=100 * x.combined_gap / f.close,
        volume15=a.ratio,
        volume60=b.ratio,
        strength70=100 * strength,
        stable=100 * (f.close / m.close.iloc[-4] - 1),
    )
    result["values"] = {
        k: float(v) if np.isfinite(v) else None for k, v in values.items()
    }
    return result


def profit_exit(position, bar, price, peak, trail_gap):
    """Use a full post-entry hour. Never change the exchange's protective stop."""
    if bar - position["opened"] < 3600:
        return False
    entry = position["entry"]
    risk = entry - position["initial_stop"]
    return peak >= entry + 1.25 * risk and price <= peak - max(trail_gap, 0.6 * risk)


def cost_ok(gap, cost):
    # Compare the pre-existing ATR/support distance with round-trip friction.
    return 0 < cost <= gap / 4
