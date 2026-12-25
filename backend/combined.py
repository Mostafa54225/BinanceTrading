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
