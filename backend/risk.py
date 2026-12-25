"""UTC, mark-to-market loss limits and execution accounting shared by replay and paper."""

from datetime import UTC, datetime
from decimal import Decimal

from .config import Risk


def floor_step(v, step):
    d = Decimal(str(step))
    return float((Decimal(str(v)) // d) * d) if step else v


def portfolio(capital):
    return dict(
        initial=capital,
        cash=capital,
        positions={},
        fees=0.0,
        turnover=0.0,
        peak=capital,
        streak=0,
        until=0,
        periods={},
        halt=False,
        closed=[],
        curve=[],
        realized=0.0,
    )


def equity(b):
    return b["cash"] + sum(p["qty"] * p["mark"] for p in b["positions"].values())


def check(b, t, r: Risk):
    value = equity(b)
    b["peak"] = max(value, b["peak"])
    now = datetime.fromtimestamp(t, UTC)
    for key, fmt in zip(("day", "week", "month"), ("%Y-%m-%d", "%G-%V", "%Y-%m")):
        date = now.strftime(fmt)
        if b["periods"].get(key, {}).get("date") != date:
            b["periods"][key] = dict(
                date=date, start=b.get("last", b["initial"]), blocked=False
            )
    b["last"] = value
    if value <= b["peak"] * (1 - r.drawdown):
        b["halt"] = True
    reason = "drawdown halt" if b["halt"] else ""
    for key, limit in [("day", r.daily), ("week", r.weekly)]:
        period = b["periods"][key]
        if value <= period["start"] * (1 - limit):
            period["blocked"] = True
        if period["blocked"]:
            reason = reason or key + " loss limit"
    if t < b["until"]:
        reason = reason or "loss cooldown"
    return reason


def size(b, sig, r: Risk, rules, t, correlation=0.0, capacity=float("inf")):
    if check(b, t, r) or sig["action"] != "BUY" or sig["rr"] < r.rr:
        return 0.0
    positions = b["positions"]
    if sig["symbol"] in positions or len(positions) >= r.slots:
        return 0.0
    value = equity(b)
    exposure = sum(p["mark"] * p["qty"] for p in positions.values())
    opened = sum(
        max(0, p["mark"] - p["stop"] + p["cost"]) * p["qty"] for p in positions.values()
    )
    price = sig["entry"]
    distance = price - sig["stop"]
    if not 0 < distance < price or sig["target"] <= price:
        return 0.0
    risk = (
        value
        * min(r.risk, r.maximum)
        * min(1, 0.05 * price / distance)
        * (0.5 if correlation > 0.7 else 1)
    )
    budget = min(risk, value * r.aggregate - opened)
    funds = min(
        b["cash"],
        value * r.asset,
        value * r.exposure - exposure,
        rules.get("max_value", 1e30),
    )
    qty = floor_step(
        max(
            0,
            min(
                budget / (distance + sig["cost"]),
                funds / (price + sig["cost"]),
                capacity,
                rules["max_qty"],
            ),
        ),
        rules["step"],
    )
    return (
        qty
        if qty >= rules["min_qty"] and qty * sig["stop"] >= rules["min_value"]
        else 0.0
    )


def buy(b, sig, q, price, fee, t):
    symbol = sig["symbol"]
    if q <= 0 or q * price + fee > b["cash"] + 1e-8 or symbol in b["positions"]:
        raise ValueError("Invalid fill")
    b["cash"] -= price * q + fee
    b["fees"] += fee
    b["turnover"] += price * q
    b["positions"][symbol] = dict(
        sig,
        qty=q,
        start_qty=q,
        mark=price,
        entry=price,
        basis=price + fee / q,
        opened=t,
        initial_stop=sig["stop"],
        partial=False,
        net=0.0,
        entry_fee=fee,
        exit_fee=0.0,
        slippage=price / sig["entry"] - 1,
    )


def sell(b, symbol, q, price, fee, t, reason, r):
    p = b["positions"][symbol]
    if q <= 0 or q > p["qty"] + 1e-12:
        raise ValueError("Spot inventory")
    pnl = (price - p["basis"]) * q - fee
    b["cash"] += price * q - fee
    b["fees"] += fee
    b["turnover"] += price * q
    b["realized"] += pnl
    p["exit_fee"] += fee
    p["net"] += pnl
    p["qty"] -= q
    if p["qty"] > 1e-12:
        p["partial"] = True
        return
    del b["positions"][symbol]
    b["closed"].append(dict(p, symbol=symbol, exit=price, time=t, reason=reason))
    b["streak"] = b["streak"] + 1 if p["net"] < 0 else 0
    if b["streak"] >= r.streak:
        b["until"] = t + r.cooldown
        b["streak"] = 0


def exit_event(p, o, h, low, c, r):
    # Stop first for bars where both prices are possible. Never backdate a raised stop.
    p["mark"] = c
    if low <= p["stop"]:
        return "stop", min(o, p["stop"]), 1
    if h >= p["target"]:
        return "target", p["target"], 1
    gap = p["entry"] - p["initial_stop"]
    if r.trailing:
        p["stop"] = max(p["stop"], c - 1.5 * gap)
    if c >= p["entry"] + gap:
        if r.breakeven:
            p["stop"] = max(p["stop"], p["entry"] + p["cost"])
        if r.partial and not p["partial"]:
            return "partial", c, 0.5
    return "", c, 0
