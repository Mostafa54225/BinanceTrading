"""Testnet scanner selection and the optional bounded order exercise."""

import asyncio
import secrets
import time

from . import active, five, stock_news
from .engine import Engine
from .exchange import liquidity
from .execution import Broker
from .market import scan, stream, universe
from .risk import floor_step, sell, size
from .storage import client_id

NAME = "Testnet cycle"
HOLD = 60
ATTEMPTS = 3
NOTIONAL = 25.0
SESSION = 600


class PracticeBroker(Broker):
    async def fills(self, symbol, order, side):
        result = await super().fills(symbol, order, side)
        if side == "SELL" and result[0]:
            self.last_sale = (symbol, result[1])
        return result

    async def protect(self, s):
        # A market sale after a base-asset commission can leave sub-step dust.
        e = self.e
        p = e.book["positions"][s]
        if (
            p["strategy"] in (NAME, five.NAME, *active.MODELS.values())
            and p.get("partial")
            and p["qty"] < e.rules[s]["step"]
        ):
            symbol, price = self.last_sale
            if symbol != s:
                raise ValueError("Missing sale price")
            dust = e.state.setdefault("dust", {})
            dust[s] = dust.get(s, 0) + p["qty"]
            # Write off the unsellable remainder without crediting cash. Use
            # ordinary close accounting so fees, losses and cooldowns still apply.
            residual = p["qty"]
            sell(
                e.book,
                s,
                residual,
                0,
                0,
                time.time(),
                "residual write-off",
                e.plan.limits,
            )
            e.book["closed"][-1].update(exit=price, residual=residual)
            e.record(f"{s} residual below one lot step")
            return
        await super().protect(s)


class TestnetEngine(Engine):
    @property
    def auto_amount(self):
        if self.state.get("active_model"):
            return min(active.ORDER_CAP, self.book["initial"] * self.plan.limits.asset)
        return NOTIONAL

    async def tick(self):
        await super().tick()
        if self.state.get("active_model"):
            active.budget(self, time.time())

    def __init__(self, cfg, store, mode=None, notify=None):
        super().__init__(cfg, store, mode, notify)
        if self.mode != "TESTNET":
            raise ValueError("Testnet only")
        self.broker = PracticeBroker(self)
        self.worker = None
        self.news = {}
        self.auto_note = ""
        if self.practice:
            # Recovery may manage an existing position, never start another buy.
            self.practice["ending"] = True
            self.practice["message"] = "Interrupted session"

    @property
    def practice(self):
        return self.state.get("practice")

    @property
    def auto(self):
        return self.state.get("auto_5m", False)

    def start(self):
        self.record("Engine started")
        self.worker = asyncio.create_task(self.run_scanner())
        self.tasks = [
            asyncio.create_task(self.watch()),
            asyncio.create_task(stream(self)),
            asyncio.create_task(stock_news.watch(self)),
            self.worker,
        ]

    async def run_scanner(self):
        while self.practice:
            try:
                if time.time() - self.metadata > 1800:
                    await universe(self)
                async with self.lock:
                    await self.step()
            except Exception as exc:
                self.alert("Testnet cycle " + type(exc).__name__)
            await asyncio.sleep(2)
        if self.auto:
            await five.run(self, order_plan)
        else:
            await scan(self)

    async def scanner_command(self, action, profile=None):
        async with self.lock:
            if profile is not None and (
                action != "auto_5m" or profile not in active.MODELS
            ):
                raise ValueError("Invalid Testnet strategy")
            if action == "end_practice":
                if not self.practice:
                    raise ValueError("No session")
                self.practice["ending"] = True
                self.practice["message"] = "Finishing"
                self.record("Ending Testnet cycles")
                return
            if (
                action not in ("practice", "auto_5m", "hourly")
                or self.auto != (action == "hourly")
                or self.practice
                or (self.observer and action == "practice")
                or self.ex.mode != "TESTNET"
                or self.state["status"] not in ("running", "paused", "stopped")
                or (
                    not self.observer
                    and (
                        not self.state.get("funded")
                        or not self.broker.verified
                        or time.time() - self.broker.last_sync > 60
                    )
                )
                or (action != "hourly" and not self.plan.pairs)
                or self.book["positions"]
                or self.state["orders"]
                or self.store.pending(self.mode)
                or self.store.failed
                or not self.worker
                or self.worker.done()
            ):
                raise ValueError("Testnet session unavailable")
            # Normal decisions hold this same lock. Never cancel a broker request.
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            self.scanner.clear()
            self.auto_note = ""
            self.eligible = 0
            self.scan_time = 0
            if action == "practice":
                now = time.time()
                self.state["practice"] = dict(
                    id=secrets.token_hex(12),
                    attempts=0,
                    limit=ATTEMPTS,
                    amount=NOTIONAL,
                    hold=HOLD,
                    next=now,
                    expires=now + SESSION,
                    ending=False,
                    message="Waiting for quotes",
                    symbol=None,
                )
                message = "Testnet cycles started. Strategy suspended"
            else:
                self.state["auto_5m"] = action == "auto_5m"
                self.state["active_model"] = profile
                message = (
                    f"{active.MODELS[profile]} selected · 1,000 USDT Testnet budget"
                    if profile
                    else "5m Spot signals selected"
                    if self.auto
                    else "Hourly strategy restored"
                )
            if self.state["status"] != "emergency":
                self.state["status"] = (
                    "paused" if self.observer or action == "hourly" else "running"
                )
            self.record(message)
            self.tasks.remove(self.worker)
            self.worker = asyncio.create_task(self.run_scanner())
            self.tasks.append(self.worker)

    async def command(self, action, symbol=None, plan=None):
        if action in ("practice", "end_practice", "auto_5m", "hourly"):
            return await self.scanner_command(action)
        if self.auto and action == "settings" and (not plan or not plan.pairs):
            raise ValueError("5m mode requires configured pairs")
        if self.practice and action == "settings":
            raise ValueError("Finish Testnet cycles first")
        if self.practice and action in ("emergency", "stop", "close", "close_all"):
            self.practice["ending"] = True
        await super().command(action, symbol, plan)

    def snapshot(self):
        data = super().snapshot()
        note = self.auto_note
        if self.auto:
            bar = int(time.time() // five.PERIOD) * five.PERIOD
            data["scanner"] = [
                v
                for v in data["scanner"]
                if v["bar"] == bar and v["version"] == self.version
            ]
            if not data["scanner"]:
                note = "Waiting for current Spot candles"
            elif set(self.book["positions"]) - {v["symbol"] for v in data["scanner"]}:
                note = "Waiting for a closed candle for the open position"
            elif self.state.get("auto_trade_bar") == bar and not self.book["positions"]:
                note = "Order attempted this candle. Check activity for fills."
            elif time.time() - bar > five.MAX_AGE and not self.book["positions"]:
                note = "Waiting for the next 5m close"
        return dict(
            data,
            practice=self.practice,
            practice_available=not self.observer and not self.auto,
            auto_5m=self.auto,
            active_model=self.state.get("active_model"),
            active_models=active.MODELS,
            stock_news=(
                self.news
                if self.news.get("ready") == stock_news.bucket(time.time())
                else {"error": self.news.get("error", False)}
            )
            if self.state.get("active_model") == "news"
            else None,
            active_equity=self.state.get("active_budget", {}).get(
                "cash", self.book["initial"]
            ),
            auto_amount=self.auto_amount,
            auto_max_age=five.MAX_AGE,
            auto_note=note,
        )

    async def step(self):
        run = self.practice
        now = time.time()
        positions = self.book["positions"]
        if self.mode != "TESTNET" or self.ex.mode != "TESTNET" or self.observer:
            raise ValueError("Testnet only")
        if now >= run["expires"] or (not positions and run["attempts"] >= ATTEMPTS):
            run["ending"] = True
        if (
            not positions
            and run["ending"]
            and self.broker.verified
            and not self.store.pending(self.mode)
        ):
            self.state.pop("practice")
            if self.state["status"] == "running":
                self.state["status"] = "paused"
            self.record("Testnet cycles finished")
            return
        if self.state["status"] != "running":
            run["message"] = "Paused"
            return
        if positions:
            s, p = next(iter(positions.items()))
            if len(positions) != 1 or s != run["symbol"] or p["strategy"] != NAME:
                raise ValueError("Unexpected position")
            run["next"] = p["opened"] + HOLD
            if now < run["next"] and not run["ending"]:
                run["message"] = "Holding"
                return
            if not (
                self.broker.verified
                and now - self.broker.last_sync < 60
                and self.fresh(s)
                and p.get("oco")
            ):
                run["message"] = "Waiting for safe exit"
                return
            run["message"] = "Selling"
            await self.close(s, "timed exit")
            run["next"] = time.time() + 10
            return
        if run["ending"] or not self.broker.verified:
            run["message"] = "Reconciling"
            return
        if now < run["next"]:
            return
        run["next"] = now + 10
        run["message"] = "Checking liquidity"
        tickers = await self.ex.get("ticker/24hr", 80)
        volume = {v["symbol"]: float(v["quoteVolume"]) for v in tickers}
        candidates = [
            s
            for s in self.plan.pairs
            if s in self.rules and volume.get(s, 0) >= self.plan.min_volume
        ]
        self.eligible = len(candidates)
        self.scan_time = time.time()
        block = self.guard()
        run["message"] = block or "Waiting for liquid pair"
        if block:
            return
        for s in sorted(candidates, key=volume.get, reverse=True):
            r = self.rules[s]
            if (
                not self.fresh(s)
                or not r["oco"]
                or not {"MARKET", "STOP_LOSS", "LIMIT_MAKER"} <= set(r["types"])
            ):
                continue
            try:
                depth = liquidity(
                    await self.ex.get("depth", 5, symbol=s, limit=100), NOTIONAL
                )
            except ValueError:
                continue
            now = time.time()
            if self.guard() or run["ending"] or now >= run["expires"]:
                return
            if (
                not self.fresh(s)
                or abs(self.prices[s][0] / depth["ask"] - 1) > 0.003
                or max(depth["spread"], depth["slip"]) > self.plan.max_spread
                or depth["depth"] < 3 * NOTIONAL
            ):
                continue
            sig, q = order_plan(self, s, r, depth, now)
            if not q:
                continue
            run.update(
                symbol=s,
                attempts=run["attempts"] + 1,
                message="Buying",
                next=now + HOLD,
            )
            cid = client_id(self.mode, NAME, run["id"], run["attempts"])
            self.record(f"BUY {s} {cid} Testnet cycle {run['attempts']}")
            try:
                await self.broker.enter(sig, q, cid)
            except Exception:
                run["ending"] = True
                self.state["status"] = "emergency"
                self.record(f"CRITICAL {s} Testnet cycle entry or protection uncertain")
                raise
            return


def order_plan(e, s, r, depth, now):
    slip = max(e.plan.slip, depth["slip"])
    px = depth["ask"] * (1 + slip)
    cost = px * (2 * (e.plan.fee + slip) + depth["spread"])
    stop = floor_step(px * 0.99, r["tick"])
    target = floor_step(
        px + cost + (px - stop + cost) * (e.plan.limits.rr + 0.25), r["tick"]
    )
    sig = dict(
        symbol=s,
        action="BUY",
        strategy=NAME,
        regime="execution test",
        version="testnet-cycle-1",
        entry=px,
        stop=stop,
        target=target,
        cost=cost,
        rr=(target - px - cost) / (px - stop + cost),
    )
    cap = min(
        NOTIONAL, e.broker.free.get("USDT", 0) / (1 + e.plan.fee), depth["depth"] * 0.1
    )
    qty = size(e.book, sig, e.plan.limits, r, now, 0, cap / px)
    covered = floor_step(qty * (1 - e.plan.fee), r["step"])
    if (
        not r["min_price"] <= stop < px < target <= r["max_price"]
        or covered <= 0
        or covered < r["min_qty"]
        or covered * stop < r["min_value"]
        or qty * target > r["max_value"]
    ):
        qty = 0
    return sig, qty
