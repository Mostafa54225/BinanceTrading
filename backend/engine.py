import asyncio
import time

from .config import Plan
from .exchange import Exchange, liquidity
from .execution import Broker, fingerprint
from .market import scan, stream
from .performance import monitor
from .risk import buy, check, equity, exit_event, floor_step, portfolio, sell, size
from .storage import client_id


class Engine:
    def __init__(self, cfg, store, mode=None, notify=None):
        self.cfg = cfg
        self.mode = mode or cfg.mode
        if self.mode not in ("PAPER", "BACKTEST", "TESTNET"):
            raise ValueError("Live trading disabled")
        self.store = store
        self.state = store.load(self.mode) or dict(
            book=portfolio(cfg.capital),
            plan=cfg.plan.model_dump(),
            status="running" if self.mode == "PAPER" else "paused",
            logs=[],
            orders=[],
            seen={},
        )
        self.plan = Plan.model_validate(self.state["plan"])
        self.version = fingerprint(self.plan)
        self.private = self.mode == "TESTNET"
        self.observer = self.private and not (
            cfg.testnet_key.get_secret_value() or cfg.testnet_secret.get_secret_value()
        )
        if self.private:
            self.plan.limits.trailing = self.plan.limits.partial = (
                self.plan.limits.breakeven
            ) = False
            self.state["plan"] = self.plan.model_dump()
            self.version = fingerprint(self.plan)
        if self.private and not self.observer and not store.pg:
            raise ValueError("PostgreSQL required")
        self.ex = Exchange(cfg, self.mode)
        self.ex.entry_allowed = lambda symbol: (
            self.state["status"] == "running"
            and self.fresh(symbol)
            and time.time() - self.broker.last_sync < 60
            and not self.store.failed
            and not check(self.book, time.time(), self.plan.limits)
        )
        self.broker = Broker(self)
        self.notify = notify
        self.scanner = {}
        self.daily_cache = {}
        self.rules = {}
        self.prices = {}
        self.eligible = 0
        self.feed = self.metadata = self.scan_time = 0
        self.heartbeat = time.time()
        self.lock = asyncio.Lock()
        self.alerts = {}
        self.tasks = []
        self.reason = "initializing"
        self.stats = monitor(self.book["closed"])
        if self.private:
            self.state["status"] = (
                "paused" if self.state["status"] != "emergency" else "emergency"
            )
        self.job = None

    @property
    def book(self):
        return self.state["book"]

    def record(self, event="", settled=None):
        if event:
            self.state["logs"] = (
                self.state["logs"] + [dict(time=time.time(), message=event)]
            )[-150:]
        self.store.save(self.mode, self.state, event, settled)
        if event and self.notify:
            self.notify(self.mode + " | " + event)

    def alert(self, msg):
        if time.time() - self.alerts.get(msg, 0) > 120:
            self.alerts[msg] = time.time()
            self.record(msg)

    def start(self):
        self.record("Engine started")
        self.tasks = [asyncio.create_task(self.watch())]
        if self.mode != "BACKTEST":
            self.tasks.extend(
                [asyncio.create_task(stream(self)), asyncio.create_task(scan(self))]
            )

    async def shutdown(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.ex.public.aclose()
        if not self.store.failed:
            self.record("Engine stopped")

    def fresh(self, s):
        now = time.time()
        return now - self.feed < 10 and abs(now - self.prices.get(s, (0, 0))[1]) < 12

    def guard(self):
        if self.store.failed:
            return "storage offline"
        if self.state["status"] != "running":
            return self.state["status"]
        if self.mode == "BACKTEST":
            return "offline replay"
        if self.private and (
            not self.broker.verified or time.time() - self.broker.last_sync > 60
        ):
            return "exchange unverified"
        if (
            time.time() - self.metadata > 2100
            or time.time() - self.feed > 10
            or time.time() - self.scan_time > 180
        ):
            return "market data unavailable"
        if not all(self.fresh(s) for s in self.book["positions"]):
            return "stale holding"
        return check(self.book, time.time(), self.plan.limits)

    async def decide(self, item):
        s = item["symbol"]
        now = time.time()
        if item.get("version", self.version) != self.version:
            return
        p = self.book["positions"].get(s)
        if (
            not self.fresh(s)
            or now - item["at"] > 45
            or now - item["bar"] > 900
            or now - item["bar"] < 300
        ):
            return
        if p:
            if (not self.private or self.broker.verified) and any(
                v["action"] == "SELL" and v["strategy"] == p["strategy"]
                for v in item["signals"]
            ):
                await self.close(s, "signal")
            return
        if (
            item["action"] != "BUY"
            or self.guard()
            or item["quote_volume"] < self.plan.min_volume
        ):
            return
        if self.state["seen"].get(s) == item["bar"] or self.stats.get(
            item["strategy"], {}
        ).get("suspended"):
            return
        if (
            self.plan.pairs
            and s not in self.plan.pairs
            or item["strategy"] not in self.plan.strategies
        ):
            return
        rules = self.rules[s]
        if self.private and not rules["oco"]:
            return
        price = self.prices[s][0]
        book = liquidity(
            await self.ex.get("depth", 5, symbol=s, limit=100),
            equity(self.book) * self.plan.limits.asset,
        )
        if (
            self.guard()
            or not self.fresh(s)
            or abs(price / book["ask"] - 1) > 0.003
            or book["spread"] > self.plan.max_spread
            or book["slip"] > self.plan.max_spread
        ):
            return
        px = book["ask"] * (1 + max(self.plan.slip, book["slip"]))
        sig = dict(
            next(v for v in item["signals"] if v["strategy"] == item["strategy"]),
            version=self.version,
        )
        cost = px * (
            2 * (self.plan.fee + max(self.plan.slip, book["slip"])) + book["spread"]
        )
        adjusted = dict(
            sig,
            entry=px,
            cost=cost,
            rr=(sig["target"] - px - cost) / max(1e-12, px - sig["stop"] + cost),
        )
        q = size(
            self.book,
            adjusted,
            self.plan.limits,
            rules,
            now,
            item["correlation"],
            book["depth"] / px * 0.1,
        )
        if not q:
            return
        sig["cost"] = cost
        self.state["seen"][s] = item["bar"]
        cid = client_id(self.mode, s, item["bar"], "BUY")
        self.record(f"BUY {s} {cid} {sig['why']}")
        if self.private:
            try:
                await self.broker.enter(sig, q, cid)
            except Exception:
                self.state["status"] = "emergency"
                self.record(
                    f"CRITICAL {s} entry or protection uncertain. Check exchange immediately."
                )
                raise
        else:
            buy(self.book, sig, q, px, q * px * self.plan.fee, now)
            self.record(f"BUY filled {q} {s} @ {px}")

    async def close(self, s, reason, fraction=1):
        if s not in self.book["positions"] or not self.fresh(s):
            raise ValueError("stale or missing position")
        if self.private:
            if not self.broker.verified:
                raise ValueError("unverified")
            try:
                await self.broker.close(s, reason)
            except Exception:
                self.state["status"] = "emergency"
                self.record(
                    f"CRITICAL {s} close uncertain. Check exchange protection immediately."
                )
                raise
            return
        p = self.book["positions"][s]
        rule = self.rules[s]
        q = floor_step(p["qty"] * fraction, rule["step"]) if fraction < 1 else p["qty"]
        px = self.prices[s][0] * (1 - self.plan.slip - self.plan.max_spread / 2)
        if q < rule["min_qty"] or q * px < rule["min_value"]:
            return
        sell(
            self.book,
            s,
            q,
            px,
            q * px * self.plan.fee,
            time.time(),
            reason,
            self.plan.limits,
        )
        self.record(f"SELL filled {q} {s} @ {px} | {reason}")
        self.stats = monitor(self.book["closed"])

    async def tick(self):
        now = time.time()
        if (
            self.private
            and not self.observer
            and now - self.broker.last_sync > 25
            and self.rules
        ):
            try:
                await self.broker.sync()
            except Exception as exc:
                self.broker.verified = False
                self.broker.last_sync = now
                self.alert("Reconciliation required " + type(exc).__name__)
        for s, p in list(self.book["positions"].items()):
            if not self.fresh(s) or s not in self.rules:
                self.alert("No fresh price " + s)
                continue
            px = self.prices[s][0]
            p["mark"] = px
            if not self.private:
                reason, _, frac = exit_event(p, px, px, px, px, self.plan.limits)
                if reason:
                    await self.close(s, reason, frac)
        if self.private and not self.state.get("funded"):
            self.reason = "exchange unverified"
            return
        prev = self.book["periods"].copy()
        limit = check(self.book, now, self.plan.limits)
        if limit:
            self.alert("Risk limit " + limit)
        self.reason = self.guard()
        for unit, v in prev.items():
            if self.book["periods"][unit]["date"] != v["date"]:
                self.record(f"{unit} P&L {equity(self.book) - v['start']:.2f} USDT")
        curve = self.book["curve"]
        if not curve or now - curve[-1][0] >= 60:
            curve.append([int(now), equity(self.book)])
            self.book["curve"] = curve[-10080:]
            self.stats = monitor(self.book["closed"])
            self.record()

    async def watch(self):
        while True:
            try:
                async with self.lock:
                    if self.mode != "BACKTEST":
                        await self.tick()
                    self.heartbeat = time.time()
            except Exception as exc:
                if self.store.failed:
                    if self.notify:
                        self.notify("Database failed. Entries blocked.")
                    return
                self.state["status"] = "emergency"
                self.alert("Risk monitor fault " + type(exc).__name__)
            await asyncio.sleep(1)

    async def command(self, action, symbol=None, plan=None):
        if action == "emergency":
            self.state["status"] = "emergency"
            self.reason = "emergency"
            self.record("Emergency stop")
            return
        async with self.lock:
            if (
                self.private
                and action in ("start", "resume")
                and (
                    self.observer
                    or not self.broker.verified
                    or time.time() - self.broker.last_sync > 60
                )
            ):
                raise ValueError("Verify Testnet account first")
            if action in ("start", "resume", "pause", "stop"):
                if self.state["status"] == "emergency" and action != "start":
                    raise ValueError("manual start required")
                self.state["status"] = {
                    "start": "running",
                    "resume": "running",
                    "pause": "paused",
                    "stop": "stopped",
                }[action]
            elif action in ("close", "close_all"):
                for s in (
                    list(self.book["positions"]) if action == "close_all" else [symbol]
                ):
                    await self.close(s, "operator")
                    if self.private:
                        await self.broker.sync()
            elif action == "settings":
                if (
                    self.mode == "LIVE"
                    or self.book["positions"]
                    or not plan
                    or (self.job and not self.job.done())
                ):
                    raise ValueError("configuration locked")
                if self.private and (
                    plan.limits.trailing or plan.limits.partial or plan.limits.breakeven
                ):
                    raise ValueError("Static OCO only on Testnet")
                if set(plan.strategies) & {"ML", "Scalp"}:
                    raise ValueError("research only")
                self.plan = plan
                self.version = fingerprint(plan)
                self.state.setdefault("history", []).append(self.state["plan"])
                self.state.update(plan=plan.model_dump())
                self.scanner.clear()
            else:
                raise ValueError("action")
            self.record(
                action + " " + (symbol or "") + (" " + self.version if plan else "")
            )

    def snapshot(self):
        now = time.time()
        b = self.book
        val = equity(b)
        return dict(
            observer=self.observer,
            mode=self.mode,
            status=self.state["status"],
            reason=self.reason
            if self.state["status"] == "running"
            else self.state["status"],
            plan=self.plan.model_dump(),
            previous=self.state.get("history", [None])[-1],
            version=self.version,
            equity=val if not self.private or self.state.get("funded") else None,
            cash=b["cash"] if not self.private or self.state.get("funded") else None,
            realized=b["realized"],
            fees=b["fees"],
            exposure=(val - b["cash"]) / val if val else 0,
            drawdown=1 - val / b["peak"],
            periods={k: val - p["start"] for k, p in b["periods"].items()},
            positions=b["positions"],
            closed=b["closed"][-100:],
            curve=b["curve"],
            logs=self.state["logs"][-60:],
            orders=self.state["orders"],
            performance=self.stats,
            scanner=sorted(
                [
                    dict(x, last=self.prices.get(s, (x["entry"],))[0])
                    for s, x in self.scanner.items()
                    if now - x["at"] < 1200
                ],
                key=lambda x: (x["action"] != "BUY", -x["score"]),
            ),
            eligible=self.eligible,
            feed=now - self.feed < 10,
            scan=now - self.scan_time < 180,
            verified=self.broker.verified if self.private else None,
            heartbeat=self.heartbeat,
        )
