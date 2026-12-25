"""Walk-forward Spot replay. UTC close signals, latency, constrained volume and pessimistic exits."""

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import TimeSeriesSplit

from .config import Plan
from .download import validate
from .execution import fingerprint
from .ml import predict
from .performance import metrics
from .risk import buy, check, equity, exit_event, floor_step, portfolio, sell, size
from .strategies import bars, features, signal


def read(sym):
    if not re.fullmatch("[A-Z0-9]{2,16}USDT", sym):
        raise ValueError(sym)
    return validate(pd.read_csv("data/" + sym + ".csv", index_col=0, parse_dates=True))


def history(df, btc):
    h = bars(df, "1h")
    f = features(
        h, bars(df, "15min"), df, bars(df, "4h"), bars(df, "1D"), bars(btc, "1h")
    )
    # Require a full prior rolling day of execution data.
    full = (
        df.index.to_series().diff().dt.total_seconds().eq(300).rolling(288).sum() == 288
    )
    valid = full.shift(1, fill_value=False).reindex(f.index, fill_value=False)
    f["complete"] = valid
    f["quote_24h"] = (h.close * h.volume).rolling(24).sum().shift(1).reindex(f.index)
    f["sma"] = f.close.rolling(50).mean()
    f["long"] = f.close.rolling(200).mean()
    return f.dropna(subset=["sma", "long"])


def events(f, df):
    offsets = df.index.get_indexer(f.index)
    raw = df.to_numpy(dtype=float, copy=True)
    # Capacity uses the prior completed bar, never future volume.
    raw[1:, 4] = raw[:-1, 4].copy()
    raw[0, 4] = 0
    stamps = np.array(
        df.index.astype("int64")
        // (10 ** {"s": 0, "ms": 3, "us": 6, "ns": 9}[df.index.unit])
    )
    return [
        (int(stamps[i]), row, raw[i : i + 12], stamps[i : i + 12])
        for i, row in zip(offsets, f.itertuples())
        if i >= 0 and len(raw[i : i + 12]) == 12 and stamps[i + 11] - stamps[i] == 3300
    ]


def replay(
    seq, symbol, name, plan, rules, adaptive=True, stress=False, latency=1, crash=False
):
    if not seq or latency < 1 or latency >= 12:
        raise ValueError("invalid replay")
    b = portfolio(10000.0)
    b["curve"].append([seq[0][0], b["initial"]])
    r = plan.limits
    spread = 0.0002 * (4 if stress else 1)
    impact = spread / 2 + plan.slip * (3 if stress else 1)
    fee = plan.fee * (1.5 if stress else 1)
    if stress:
        plan = plan.model_copy(update={"fee": fee, "slip": impact - spread / 2})
    previous = None
    for t, x, raw, stamp in seq:
        if previous and t - previous > 3600 and symbol in b["positions"]:
            # Unknown path across an outage. Assume stop triggered and gap slippage.
            p = b["positions"][symbol]
            price = min(raw[0, 0], p["stop"]) * (1 - impact)
            sell(b, symbol, p["qty"], price, p["qty"] * price * fee, t, "data gap", r)
        previous = t
        check(b, t, r)
        if name == "SMA":
            sig = dict(
                symbol=symbol,
                strategy=name,
                regime=x.regime,
                action="BUY" if x.sma > x.long else "SELL",
                entry=x.close,
                stop=x.close - 2 * x.atr,
                target=x.close + 6 * x.atr,
                cost=x.close * 2 * (impact + fee),
                rr=2.0,
            )
        else:
            sig = signal(
                x, name, symbol, plan, rules["tick"], spread, adaptive=adaptive
            )
        if (
            not getattr(x, "complete", True)
            or getattr(x, "quote_24h", float("inf")) < plan.min_volume
        ) and sig["action"] == "BUY":
            sig["action"] = "HOLD"
        existing = symbol in b["positions"]
        if existing or sig["action"] == "BUY":
            for i, (o, h, lo, c, vol) in enumerate(raw):
                when = int(stamp[i])
                cap = floor_step(vol * 0.001, rules["step"])
                if i == latency and not existing and sig["action"] == "BUY":
                    px = o * (1 + impact)
                    adjusted = dict(sig, entry=px, cost=px * 2 * (impact + fee))
                    adjusted["rr"] = (sig["target"] - px - adjusted["cost"]) / max(
                        1e-12, px - sig["stop"] + adjusted["cost"]
                    )
                    q = size(b, adjusted, r, rules, when, capacity=cap)
                    if q:
                        buy(b, sig, q, px, q * px * fee, when)
                p = b["positions"].get(symbol)
                if not p:
                    continue
                if crash and when > p["opened"]:
                    crash = False
                    o = h = lo = c = min(p["entry"] * 0.70, o)
                if i == latency and sig["action"] == "SELL":
                    reason, px, frac = "signal", o, 1
                elif p.get("pending"):
                    reason, px, frac = p["pending"], o, 1
                else:
                    reason, px, frac = exit_event(p, o, h, lo, c, r)
                if reason:
                    px *= 1 - impact
                    q = min(
                        cap,
                        floor_step(p["qty"] * frac, rules["step"])
                        if frac < 1
                        else p["qty"],
                    )
                    if frac == 1:
                        p["pending"] = reason
                    if q and q * px >= rules["min_value"] and q >= rules["min_qty"]:
                        sell(b, symbol, q, px, q * px * fee, when, reason, r)
                check(b, when, r)
        b["curve"].append([t + 3600, equity(b)])
    if symbol in b["positions"]:
        p = b["positions"][symbol]
        px = p["mark"] * (1 - impact)
        sell(
            b,
            symbol,
            p["qty"],
            px,
            p["qty"] * px * fee,
            t + 3600,
            "terminal valuation",
            r,
        )
        b["curve"][-1][1] = equity(b)
    return b


def run(symbol, plan=None):
    plan = plan or Plan()
    df = read(symbol)
    btc = read("BTCUSDT")
    eth = read("ETHUSDT")
    f = history(df, btc)
    path = Path("reports") / (
        symbol + "-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    )
    path.mkdir(parents=True)
    rules = json.loads(Path("data/rules.json").read_text())[symbol]
    report = dict(
        symbol=symbol,
        version=fingerprint(plan),
        plan=plan.model_dump(),
        source=[str(df.index.min()), str(df.index.max())],
        gaps=int((df.index.to_series().diff().dt.total_seconds() > 300).sum()),
        folds=[],
        excluded={"Scalp": "No historical depth or measured latency"},
    )
    for n, (train, test) in enumerate(TimeSeriesSplit(3, gap=24).split(f)):
        tr = f.iloc[train]
        ev = f.iloc[test]
        ev, info = predict(
            tr, ev, 2 * (plan.fee + plan.slip) + 0.0002, path / f"fold{n}.json"
        )
        seq = events(ev, df)
        training = events(tr.tail(8760), df)
        start, end = ev.index[0], ev.index[-1]
        row = dict(
            start=str(start),
            end=str(end),
            ml=info,
            results={},
            benchmarks={"cash": 0.0},
        )
        for k, source in [("BTC", btc), ("ETH", eth)]:
            q = source.loc[start : pd.Timestamp(seq[-1][0] + 3300, unit="s", tz="UTC")]
            row["benchmarks"][k] = float(
                10000
                * (
                    (1 - plan.fee - plan.slip - 0.0001) ** 2
                    * q.close.iloc[-1]
                    / q.open.iloc[0]
                    - 1
                )
            )
        for name in [i for i in plan.strategies if i not in ("ML", "Scalp")] + [
            "ML",
            "SMA",
        ]:
            scores = {}
            if name not in ("SMA", "ML"):
                for cutoff in (55, 65, 75):
                    train_book = replay(
                        training,
                        symbol,
                        name,
                        plan.model_copy(update=dict(min_score=cutoff)),
                        rules,
                    )
                    m = metrics(train_book)
                    scores[cutoff] = m["net_profit"] - 10000 * m["max_drawdown"]
            params = (
                plan.model_copy(update=dict(min_score=max(scores, key=scores.get)))
                if scores
                else plan
            )
            b = replay(seq, symbol, name, params, rules)
            result = metrics(b)
            result["simulated_gap_profit"] = metrics(
                replay(seq, symbol, name, params, rules, crash=True)
            )["net_profit"]
            result.update(
                fixed_profit=metrics(replay(seq, symbol, name, plan, rules))[
                    "net_profit"
                ]
                if params.min_score != plan.min_score
                else result["net_profit"],
                train_sensitivity=scores,
                cutoff=params.min_score,
                stress_profit=metrics(
                    replay(seq, symbol, name, params, rules, stress=True, latency=2)
                )["net_profit"],
                unmapped_profit=metrics(
                    replay(seq, symbol, name, params, rules, False)
                )["net_profit"],
            )
            row["results"][name] = result
            result["regime_hours"] = {
                str(key): int(val) for key, val in ev.regime.value_counts().items()
            }
            pd.DataFrame(b["curve"], columns=["time", "equity"]).to_csv(
                path / f"{n}-{name}.csv", index=False
            )
            pd.DataFrame(b["closed"]).to_csv(
                path / f"{n}-{name}-trades.csv", index=False
            )
        report["folds"].append(row)
        print(
            symbol,
            n,
            {k: round(v["net_profit"], 2) for k, v in row["results"].items()},
            flush=True,
        )
    (path / "summary.tmp").write_text(json.dumps(report, indent=2, allow_nan=False))
    (path / "summary.tmp").replace(path / "summary.json")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("symbols", nargs="+")
    parser.add_argument("--plan", type=Path)
    args = parser.parse_args()
    for symbol in args.symbols:
        run(
            symbol,
            Plan.model_validate_json(args.plan.read_text()) if args.plan else None,
        )
