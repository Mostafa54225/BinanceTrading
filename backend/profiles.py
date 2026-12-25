"""Closed-candle, long-only Spot rules. Shared between scanner and replay."""

import numpy as np

PROFILES = {
    "grid": "Adaptive Grid",
    "mean": "Mean Reversion",
    "scalp": "Scalping",
    "combined": "Channel + Trend Pullback",
    "hybrid": "Regime Hybrid",
}
REASONS = {
    "grid": "Price recrossed an adaptive grid level in a range",
    "mean": "Re-entry above the lower Bollinger band after oversold RSI",
    "scalp": "High-volume 5m breakout with positive 15m momentum",
}
LEGS = ("grid", "mean", "scalp")


def next_rung(position, close):
    return (
        close
        >= position["entry"] + (position["entry"] - position["initial_stop"]) / 0.85
    )


def enrich(out, m, q, h):
    c = m.close
    # Freeze hourly grid spacing and centre at the prior completed hour.
    # Only one rung can be held per symbol. Resetting the grid cannot fire a buy.
    anchor = h.mid.shift(1)
    step = np.maximum(1.25 * h.atr.shift(1), anchor * 0.009)
    rung = np.floor((anchor - c) / step)
    cross = (rung.shift() > rung) & (anchor == anchor.shift()) & (step == step.shift())
    flat = (out.regime == "range") & (h.atr / h.close < 0.028)
    out["grid"] = flat & cross & rung.between(0, 3) & (c < anchor)
    out["grid_exit"] = (c >= anchor) | (out.regime == "bearish")
    out["grid_gap"] = np.maximum(step * 0.85, c * 0.008)
    out["grid_score"] = 70 + 5 * rung.clip(0, 3)
    lower = m.mid - 2 * c.rolling(20).std()
    out["mean"] = (
        (c.shift() < lower.shift())
        & (c >= lower)
        & (m.rsi.shift() < 30)
        & (m.rsi > m.rsi.shift())
        & (out.regime != "bearish")
    )
    out["mean_exit"] = (c >= m.mid) | (m.rsi >= 60)
    out["mean_gap"] = np.maximum(2 * m.atr, c * 0.009)
    out["mean_score"] = 70 + (30 - m.rsi.shift()).clip(0, 25)
    out["scalp"] = (
        (c > m.high.shift().rolling(6).max())
        & (m.ratio >= 1.75)
        & (q.fast > q.mid)
        & m.rsi.between(55, 78)
        & (out.regime != "bearish")
    )
    out["scalp_exit"] = (c < m.fast) | (m.rsi < 48)
    out["scalp_gap"] = np.maximum(1.6 * m.atr, c * 0.006)
    out["scalp_score"] = 65 + (m.ratio * 5).clip(0, 30)
    for key in LEGS:
        out[key + "_exit"] |= out.regime.eq("high volatility")
        out[key] &= ~out[key + "_exit"] & (h.slow > 0) & (out[key + "_gap"] / c <= 0.06)
    trend = out.regime.eq("bullish")
    source = np.select(
        [trend & out.combined, trend & out.scalp, flat & out["mean"], flat & out.grid],
        ["combined", "scalp", "mean", "grid"],
        default="",
    )
    out["hybrid_source"] = source
    out["hybrid"] = source != ""
    for key in ("score", "gap"):
        out["hybrid_" + key] = np.select(
            [source == k for k in (*LEGS, "combined")],
            [out[k + "_" + key] for k in (*LEGS, "combined")],
            default=0.0,
        )
