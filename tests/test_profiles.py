import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import numpy as np
import pandas as pd

from backend import active, cloud, profiles
from backend.execution import Unverified
from backend.risk import portfolio
from backend.storage import Store
from scripts.northflank import configure


class CloudTests(unittest.IsolatedAsyncioTestCase):
    def test_launcher(self):
        env = dict(
            POSTGRES_URI="postgresql://t:dummy@localhost/db",
            DASHBOARD_PASSWORD="offline-test-password",
        )
        configure(env)
        self.assertEqual((env["MODE"], env["CAPITAL"]), ("TESTNET", "1000"))
        for changes in (dict(mode="LIVE"), dict(live_key="x"), dict(capital=20)):
            with self.assertRaises(ValueError):
                cloud.CloudSettings(_env_file=None, cloud_observe=True, **changes)

    async def test_migration(self):
        db = Store("sqlite:///:memory:")
        db.pg = True
        book = portfolio(20)
        book.update(cash=19, realized=-1, streak=1)
        book["closed"] = [
            dict(
                strategy=active.MODELS["combined"],
                net=-1,
                entry_fee=0,
                exit_fee=0,
                slippage=0,
                regime="range",
            )
        ]
        db.save(
            "TESTNET",
            dict(
                cloud=1,
                active_model="combined",
                auto_5m=True,
                book=book,
                plan=cloud.cloud_plan(1).model_dump(),
                orders=[],
                logs=[],
                status="paused",
                reserve=9980,
                funded=True,
                uid=7,
            ),
        )
        cfg = cloud.CloudSettings(
            _env_file=None, testnet_key="dummy", testnet_secret="dummy"
        )
        e = cloud.CloudEngine(cfg, db)

        async def reply(method, **params):
            if method == "get_account":
                return dict(
                    accountType="SPOT",
                    uid=7,
                    canTrade=True,
                    commissionRates=dict(taker="0.001"),
                    balances=[dict(asset="USDT", free="9999", locked="0")],
                )
            assert method in ("my_trades", "get_open_orders")
            return []

        e.ex.exchange.clock = AsyncMock()
        e.ex.exchange.signed = reply
        for _ in range(2):
            await e.broker.sync()
            self.assertEqual(
                (
                    e.book["cash"],
                    e.book["initial"],
                    e.state["reserve"],
                    e.broker.free["USDT"],
                ),
                (999, 1000, 9000, 999),
            )
            self.assertEqual(e.book["closed"], book["closed"])
            self.assertEqual(e.book["streak"], 1)
        self.assertEqual((e.plan.limits.slots, e.auto_amount), (5, 100))
        for model in profiles.PROFILES:
            await e.scanner_command("profile", model)
            self.assertEqual(e.snapshot()["active_model"], model)
        e.state["status"] = "running"
        with self.assertRaises(ValueError):
            await e.scanner_command("profile", "scalp")
        await e.ex.public.aclose()
        db.close()

    def test_insufficient_reserve(self):
        state = dict(book=portfolio(20), funded=True, reserve=900)
        with self.assertRaises(Unverified):
            cloud.raise_allocation(state)
        self.assertEqual(state["book"]["cash"], 20)

    def test_consistent_closed_signals(self):
        dates = pd.date_range("2026-05-01", periods=1800, freq="5min", tz="UTC")
        rng = np.random.default_rng(10)
        price = 100 + np.cumsum(rng.normal(0, 0.18, len(dates)))
        df = pd.DataFrame(
            dict(
                open=price,
                high=price + 0.1,
                low=price - 0.1,
                close=price,
                volume=rng.uniform(100, 1000, len(price)),
                quote_volume=30000.0,
            ),
            index=dates,
        )
        signals = active.signals(df)
        for m in profiles.PROFILES:
            ix = np.flatnonzero(signals[m].values & (np.arange(len(df)) > 1000))
            for j in (1455, 1799, *ix[:2]):
                cut = df.iloc[j - 999 : j + 1]
                rows = [
                    [
                        int(t.timestamp() * 1000),
                        *v[:5],
                        int(t.timestamp() * 1000) + 299999,
                        v[5],
                    ]
                    for t, v in zip(cut.index, cut.values)
                ]
                result = active.latest(
                    rows, int(signals.index[j].timestamp()), m, cloud.cloud_plan()
                )
                json.dumps(result, allow_nan=False)
                self.assertEqual(
                    result["action"] == "BUY",
                    bool(signals[m].iat[j] and signals[m + "_score"].iat[j] >= 65),
                )
                if result["action"] == "BUY":
                    held = active.latest(
                        rows,
                        int(signals.index[j].timestamp()),
                        m,
                        cloud.cloud_plan(),
                        result["source"],
                    )
                    self.assertNotEqual(held["action"], "BUY")

    def test_verified_ledgers(self):
        folder = Path("research/replay")
        results = json.loads((folder / "results.json").read_text())
        self.assertEqual(len(results), 80)
        self.assertEqual(len(json.loads(Path("research/rules.json").read_text())), 56)
        for r in results:
            ledger = pd.read_csv(folder / r["file"])
            self.assertAlmostEqual(ledger.net.sum(), r["net"], places=3)
            self.assertEqual(len(ledger), r["trades"])
            self.assertLessEqual(r["peak_slots"], 5)
            self.assertTrue((ledger.entry * ledger.start_qty <= 100.000001).all())
