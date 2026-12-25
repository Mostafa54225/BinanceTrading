"""Offline replay of five long-only profiles. No API credentials or exchange calls."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from backend import active as a
from backend import combined, profiles
from backend.config import Plan, Risk
from backend.download import validate
from backend.performance import monitor
from backend.risk import buy, check, equity, exit_event, portfolio, sell

START = pd.Timestamp("2026-05-01", tz="UTC")
END = pd.Timestamp("2026-12-01", tz="UTC")
INDEX = pd.date_range(START, END, freq="5min", inclusive="left")


def load(root, s):
    frames = []
    for m in range(5, 12):
        p = root / f"{s}-5m-2026-{m:02}.zip"
        if (
            hashlib.sha256(p.read_bytes()).hexdigest()
            != p.with_suffix(".sha256").read_text().strip()
        ):
            raise ValueError(str(p))
        frames.append(pd.read_csv(p, header=None, usecols=[0, 1, 2, 3, 4, 5, 7]))
    df = pd.concat(frames, ignore_index=True)
    df.columns = ["time", "open", "high", "low", "close", "volume", "quote_volume"]
    df.index = pd.to_datetime(df.pop("time"), unit="us", utc=True)
    if not df.index.equals(INDEX) or (df.quote_volume < 0).any():
        raise ValueError(s + " incomplete archive")
    return validate(df)


def prepare(root, rules):
    markets = {}
    picks = {k: defaultdict(list) for k in profiles.PROFILES}
    for s, r in sorted(rules.items()):
        df = load(root, s)
        f = a.signals(df)
        exits = {k: f[k + "_exit"].to_numpy() for k in (*profiles.LEGS, "combined")}
        markets[s] = (
            df.to_numpy(float),
            exits,
            f.rolling_high.to_numpy(),
            f.trail_gap.to_numpy(),
        )
        ok = (f.volume >= a.VOLUME) & (f.price * 0.001 >= r["tick"])
        for k in picks:
            for j in np.flatnonzero(ok & f[k] & (f[k + "_score"] >= 65)):
                src = f[k + "_source"].iat[j] if k in ("combined", "hybrid") else k
                reward = (
                    f.reward_multiple.iat[j]
                    if k == "combined" or src == "combined"
                    else 2.5
                )
                picks[k][j + 1].append(
                    (
                        float(f[k + "_score"].iat[j]),
                        s,
                        src,
                        float(f[k + "_gap"].iat[j]),
                        float(reward),
                        bool(f.volume.iat[j] < 1e7),
                        str(f.regime.iat[j]),
                    )
                )
    return markets, picks


def replay(markets, picks, rules, k, left, right, stress, out):
    plan = Plan(limits=Risk(slots=5, trailing=False), fee=0.0015 if stress else 0.001)
    b = portfolio(a.CAPITAL)
    pos = b["positions"]
    start = int((pd.Timestamp(left, tz="UTC") - START).total_seconds() / 300)
    end = int((pd.Timestamp(right, tz="UTC") - START).total_seconds() / 300)
    start_epoch = int(START.timestamp())
    dd = 0.0
    peak_slots = 0
    halt = None
    skips = Counter()
    used = set()

    def costs(s, px, thin):
        spread = max(
            rules[s]["tick"] / px,
            (0.0008 if stress else 0.0004) if thin else (0.0004 if stress else 0.0002),
        )
        slip = (0.001 if thin else 0.0005) * (2 if stress else 1)
        return spread, slip

    def close(s, ref, t, why):
        p = pos[s]
        spread, slip = costs(s, ref, p["thin"])
        px = ref * (1 - spread / 2 - slip)
        sell(b, s, p["qty"], px, p["qty"] * px * plan.fee, t, why, plan.limits)

    for i in range(start, end):
        t = start_epoch + 300 * i
        j = i - 1 - int(stress)
        for s, p in pos.items():
            p["mark"] = markets[s][0][i, 0]
        block = check(b, t, plan.limits)
        before = len(b["closed"])
        acted = False
        for s, p in list(pos.items()):
            raw, exits, hi, trail = markets[s]
            rule = "combined" if k == "combined" else p["source"]
            if t - 300 * int(stress) <= p["opened"]:
                continue
            if (
                exits[rule][j]
                or (
                    rule == "combined"
                    and combined.profit_exit(
                        p, t - 300 * int(stress), raw[j, 3], hi[j], trail[j]
                    )
                )
                or (rule == "grid" and profiles.next_rung(p, raw[j, 3]))
            ):
                close(s, raw[i, 0], t, "signal")
                acted = True
                break
        if not (acted or block or halt) and len(pos) < 5 and j + 1 >= start:
            for score, s, src, gap, reward, thin, regime in sorted(
                picks[k].get(j + 1, ()), key=lambda x: (-x[0], x[1])
            ):
                if s in pos:
                    continue
                raw = markets[s][0]
                o = raw[i, 0]
                spread, slip = costs(s, o, thin)
                if (
                    abs(o * (1 + spread / 2) / raw[j, 3] - 1) > 0.01
                    or spread > plan.max_spread
                ):
                    skips["drift_or_spread"] += 1
                    continue
                px = o * (1 + spread / 2 + slip)
                sig, q = a.order(
                    b,
                    s,
                    k,
                    src,
                    px,
                    gap,
                    spread,
                    slip,
                    plan,
                    rules[s],
                    t,
                    min(raw[j, 4] * 0.001, a.ORDER_CAP / px),
                    reward=reward,
                )
                if not q:
                    skips["risk_cost_or_lot"] += 1
                    continue
                sig.update(thin=thin, score=score, regime=regime)
                buy(b, sig, q, px, q * px * plan.fee, t)
                used.add(s)
                break
        peak_slots = max(peak_slots, len(pos))
        for s, p in list(pos.items()):
            why, ref, _ = exit_event(p, *markets[s][0][i, :4], plan.limits)
            if why:
                close(s, ref, t + 299, why)
        check(b, t + 299, plan.limits)
        dd = max(dd, 1 - equity(b) / b["peak"])
        if not halt and (
            b["halt"]
            or (
                len(b["closed"]) > before
                and len(b["closed"]) >= 30
                and monitor(b["closed"])[a.MODELS[k]]["suspended"]
            )
        ):
            halt = str(INDEX[i])
    for s in list(pos):
        close(s, pos[s]["mark"], t + 300, "period end")
    trades = b["closed"]
    net = equity(b) - a.CAPITAL
    assert abs(sum(p["net"] for p in trades) - net) < 1e-6 and peak_slots <= 5
    assert all(p["entry"] * p["start_qty"] <= a.ORDER_CAP + 1e-6 for p in trades)
    path = f"{left}-{right}-{k}-{'stress' if stress else 'base'}.csv"
    cols = "symbol source opened time entry exit start_qty entry_fee exit_fee net reason".split()
    pd.DataFrame(trades, columns=cols).to_csv(out / path, index=False)
    return dict(
        model=k,
        start=left,
        end_exclusive=right,
        stress=stress,
        trades=len(trades),
        pairs=len(used),
        peak_slots=peak_slots,
        trades_day=round(len(trades) * 288 / (end - start), 3),
        net=round(net, 4),
        fees=round(b["fees"], 4),
        win_pct=round(100 * sum(p["net"] > 0 for p in trades) / max(1, len(trades)), 2),
        drawdown_pct=round(100 * max(dd, 1 - equity(b) / b["peak"]), 3),
        halt=halt,
        skips=dict(skips),
        file=path,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, default=Path("data"))
    p.add_argument("--out", type=Path, default=Path("reports/benchmark"))
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rules = json.loads(Path("research/rules.json").read_text())
    markets, picks = prepare(args.data, rules)
    print("Verified", len(markets), "markets", len(INDEX), "bars each", flush=True)
    results = []
    for left, right in [("2026-06-01", "2026-09-01"), ("2026-09-01", "2026-12-01")] + [
        (f"2026-{m:02}-01", f"2026-{m + 1:02}-01") for m in range(6, 12)
    ]:
        for stress in [False, True]:
            for k in profiles.PROFILES:
                x = replay(markets, picks, rules, k, left, right, stress, args.out)
                x["month_run"] = int(right[5:7]) - int(left[5:7]) == 1
                results.append(x)
                print(left, stress, k, x["trades"], x["net"], x["halt"], flush=True)
    (args.out / "results.json").write_text(json.dumps(results, indent=2))
