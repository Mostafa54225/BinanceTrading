import numpy as np


def run_stats(profits):
    a = np.asarray(profits, dtype=float)
    loss = a[a < 0]
    pos = a[a > 0]
    streak = worst = 0
    for n in a:
        streak = streak + 1 if n < 0 else 0
        worst = max(streak, worst)
    return dict(
        trades=len(a),
        win_rate=len(pos) / max(1, len(a)),
        profit_factor=float(-pos.sum() / loss.sum()) if len(loss) else None,
        average_win=float(pos.mean()) if len(pos) else 0,
        average_loss=float(loss.mean()) if len(loss) else 0,
        expectancy=float(a.mean()) if len(a) else 0,
        max_consecutive_losses=worst,
    )


def monitor(trades):
    out = {}
    if len(trades) > 1:
        # Same inverse Student-t CDF used by scipy.stats.t.ppf.
        from scipy.special import stdtrit

    for strategy in sorted({p["strategy"] for p in trades}):
        group = [p for p in trades if p["strategy"] == strategy][-100:]
        a = np.array([p["net"] for p in group])
        curve = np.r_[0, a.cumsum()]
        sd = a.std(ddof=1) if len(a) > 1 else 0
        upper = (
            a.mean() + stdtrit(len(a) - 1, 0.99) * sd / np.sqrt(len(a))
            if len(a) > 1
            else np.inf
        )
        out[strategy] = dict(
            **run_stats(a),
            profit=float(a.sum()),
            drawdown=float((np.maximum.accumulate(curve) - curve).max()),
            trade_sharpe=float(a.mean() / sd) if sd else None,
            fees=sum(t["entry_fee"] + t["exit_fee"] for t in group),
            entry_slippage=float(np.mean([p["slippage"] for p in group])),
            suspended=bool(len(a) >= 30 and upper < 0),
            regimes={
                r: run_stats([p["net"] for p in group if p["regime"] == r])
                for r in set(p["regime"] for p in group)
            },
        )
    return out


def metrics(b):
    tm, eq = np.asarray(b["curve"], float).T
    ret = np.diff(eq) / eq[:-1]
    years = (tm[-1] - tm[0]) / 31557600
    ann = eq[-1] / b["initial"]
    growth = ann ** (1 / years) - 1 if years >= 0.08 and ann > 0 else None
    scale = np.sqrt(len(ret) / max(years, 1e-8))
    dd = 1 - eq / np.maximum.accumulate(eq)
    recover = np.where(dd < 1e-12, tm, 0)
    down = np.sqrt(np.mean(np.minimum(ret, 0) ** 2))
    pnl = np.array([p["net"] for p in b["closed"]])
    mc = None
    if len(pnl):
        paths = (
            np.random.default_rng(42).choice(pnl, (1000, len(pnl))).cumsum(axis=1)
            + b["initial"]
        )
        paths = np.column_stack((np.full(1000, b["initial"]), paths))
        mc = dict(
            p05_profit=float(np.quantile(paths[:, -1], 0.05) - b["initial"]),
            p95_drawdown=float(
                np.quantile(
                    (1 - paths / np.maximum.accumulate(paths, axis=1)).max(axis=1), 0.95
                )
            ),
        )
    return dict(
        **run_stats(pnl),
        net_profit=float(eq[-1] - b["initial"]),
        annualized=growth,
        sharpe=float(scale * ret.mean() / ret.std()) if ret.std() else None,
        sortino=float(scale * ret.mean() / down) if down else None,
        calmar=float(growth / dd.max()) if growth is not None and dd.max() else None,
        max_drawdown=float(dd.max()),
        max_underwater_days=float((tm - np.maximum.accumulate(recover)).max() / 86400),
        fees=b["fees"],
        turnover=float(b["turnover"] / eq.mean()),
        monte_carlo=mc,
        by_strategy=monitor(b["closed"]),
    )
