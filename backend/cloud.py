"""Isolated single-account policy for the unattended Oracle Testnet deployment."""

import json
import math
import time
from typing import Literal

import httpx
from pydantic import Field, model_validator

from . import active, five, profiles
from .config import Plan, Risk, Settings
from .execution import Unverified
from .practice import PracticeBroker, TestnetEngine
from .risk import check

PAIRS = [
    "DOGEUSDT",
    "SHIBUSDT",
    "PEPEUSDT",
    "FLOKIUSDT",
    "BONKUSDT",
    "WIFUSDT",
    "PENGUUSDT",
    "TRUMPUSDT",
]
MODEL = "combined"


def cloud_plan(slots=5):
    return Plan(
        pairs=PAIRS,
        strategies=["Channel"],
        min_volume=100000,
        limits=Risk(slots=slots, trailing=False),
    )


class CloudSettings(Settings):
    mode: Literal["TESTNET"] = "TESTNET"
    capital: float = Field(1000, ge=1000, le=1000)
    plan: Plan = Field(default_factory=cloud_plan)
    cloud_observe: bool = False
    secure_cookie: Literal[True] = True

    @model_validator(mode="after")
    def locked(self):
        if (
            self.plan != cloud_plan()
            or self.live_key
            or self.live_secret
            or self.live_activation
        ):
            raise ValueError("Cloud profile requires the fixed Testnet plan")
        if self.cloud_observe:
            if self.testnet_key or self.testnet_secret:
                raise ValueError("Observer cannot have keys")
        else:
            self.keys("TESTNET")
        return self


class AllocatedExchange:
    """Present a fixed cash reserve to the reconciler. Deposits and resets still mismatch."""

    def __init__(self, exchange, state):
        self.exchange = exchange
        self.state = state
        self._listed = None

    def __getattr__(self, name):
        return getattr(self.exchange, name)

    async def get(self, path, weight=2, **params):
        # Only these public scans can be scoped. Account/order reconciliation
        # must still see unexpected holdings and orders across the account.
        if params or path not in ("exchangeInfo", "ticker/24hr"):
            return await self.exchange.get(path, weight, **params)
        symbols = list(PAIRS)
        if path == "ticker/24hr" and self._listed is not None:
            symbols = self._listed
            if not symbols:
                return []
        try:
            data = await self.exchange.get(
                path, weight, symbols=json.dumps(symbols, separators=(",", ":"))
            )
        except httpx.HTTPStatusError as exc:
            if path != "exchangeInfo" or not self._unknown_symbol(exc):
                raise
            # A single delisting rejects the entire batch. Never fall back to
            # materializing the full exchange catalog on a 256 MB instance.
            data = {"symbols": []}
            for symbol in symbols:
                try:
                    item = await self.exchange.get(path, weight, symbol=symbol)
                except httpx.HTTPStatusError as single:
                    if self._unknown_symbol(single):
                        continue
                    raise
                data["symbols"].extend(item["symbols"])
        if path == "exchangeInfo":
            self._listed = [
                m["symbol"] for m in data["symbols"] if m["symbol"] in PAIRS
            ]
        return data

    @staticmethod
    def _unknown_symbol(exc):
        return (
            exc.response.status_code == 400 and exc.response.json().get("code") == -1121
        )

    async def signed(self, method, **params):
        account = await self.exchange.signed(method, **params)
        if method != "get_account":
            return account
        balances = [dict(x) for x in account["balances"]]
        (cash,) = [x for x in balances if x["asset"] == "USDT"]
        free = float(cash["free"])
        if not math.isfinite(free) or float(cash["locked"]) != 0:
            raise Unverified("Invalid Testnet balance")
        if not self.state.get("funded"):
            if free < active.CAPITAL:
                raise Unverified("Need at least 1000 virtual USDT")
            self.state["reserve"] = free - active.CAPITAL
            cash["free"] = active.CAPITAL
        else:
            cash["free"] = free - self.state["reserve"]
            if cash["free"] < 0:
                raise Unverified("Testnet reserve mismatch")
        return dict(account, balances=balances)


def raise_allocation(state):
    """A deposit is not trading income. Preserve history and loss controls."""
    book = state["book"]
    if book["initial"] == active.CAPITAL:
        return
    if book["initial"] != 20 or book["positions"] or state.get("orders"):
        raise Unverified("Cannot change an active ledger")
    delta = active.CAPITAL - book["initial"]
    if state.get("funded"):
        if state["reserve"] < delta:
            raise Unverified("Insufficient virtual reserve")
        state["reserve"] -= delta
    for account in (book, state.get("active_budget")):
        if account is None:
            continue
        for field in ("initial", "cash", "peak", "last"):
            if field in account:
                account[field] += delta
        for baseline in account["periods"].values():
            baseline["start"] += delta
    state["allocation_change"] = {"time": time.time(), "deposit": delta}


class CloudBroker(PracticeBroker):
    async def sync(self):
        await super().sync()
        e = self.e
        if (
            e.book["initial"] == 20
            and not e.book["positions"]
            and not e.store.pending(e.mode)
        ):
            self.verified = False
            raise_allocation(e.state)
            self.free["USDT"] += e.state["allocation_change"]["deposit"]
            e.record("Reconciled Testnet allocation increased by 980 virtual USDT")
            self.verified = True

    async def enter(self, sig, q, cid):
        e = self.e
        if (
            e.mode != "TESTNET"
            or e.ex.mode != "TESTNET"
            or e.observer
            or not e.auto
            or e.state.get("active_model") not in profiles.PROFILES
            or sig.get("strategy") != profiles.PROFILES[e.state["active_model"]]
            or sig["symbol"] not in PAIRS
            or e.book["initial"] != active.CAPITAL
            or sig["symbol"] in e.book["positions"]
            or len(e.book["positions"]) >= e.plan.limits.slots
            or not 0 < q * sig["entry"] <= min(e.auto_amount, self.free.get("USDT", 0))
            or e.store.pending(e.mode)
        ):
            raise Unverified("Cloud allocation blocked")
        await super().enter(sig, q, cid)


class CloudEngine(TestnetEngine):
    def __init__(self, cfg, store, mode=None, notify=None):
        if not isinstance(cfg, CloudSettings) or not store.pg:
            raise ValueError("Cloud requires PostgreSQL and the Testnet profile")
        saved = store.load("TESTNET")
        if saved is not None and (
            saved.get("cloud") != 1
            or saved.get("practice")
            or not saved.get("auto_5m")
            or saved.get("active_model") not in profiles.PROFILES
            or saved["book"]["initial"] not in (20, active.CAPITAL)
            or Plan.model_validate(saved["plan"]) not in (cloud_plan(1), cloud_plan())
            or (saved.get("funded") and not 0 <= saved.get("reserve", -1) < math.inf)
        ):
            raise ValueError("Incompatible ledger. Reconcile before deployment.")
        super().__init__(cfg, store, mode, notify)
        if not self.state.get("funded") and not store.pending(self.mode):
            raise_allocation(self.state)
        if self.plan != cloud_plan():
            from .execution import fingerprint

            self.plan = cloud_plan()
            self.state["plan"] = self.plan.model_dump()
            self.version = fingerprint(self.plan)
        self.ex = AllocatedExchange(self.ex, self.state)
        self.broker = CloudBroker(self)
        selected = self.state.get("active_model", MODEL)
        self.state.update(cloud=1, auto_5m=True, active_model=selected)
        self.version += "-" + selected
        previous = saved["status"] if saved else "new"
        if store.pending(self.mode):
            self.state["review_required"] = True
        if previous == "stopped":
            self.state["status"] = "stopped"
        # Persist a separate recovery flag so a second restart during warm-up is safe.
        self.state["recovering"] = bool(
            not self.observer
            and previous in ("new", "running", "paused")
            and (previous != "paused" or saved.get("recovering"))
            and not self.state.get("review_required")
        )

    def recovery_ready(self, now):
        if (
            self.observer
            or self.store.failed
            or not self.state.get("funded")
            or (self.book["initial"] != active.CAPITAL and not self.book["positions"])
            or not self.broker.verified
            or not 0 <= now - self.broker.last_sync <= 60
            or not 0 <= now - self.metadata <= 2100
            or not 0 <= now - self.feed < 10
            or not 0 <= now - self.scan_time < 180
            or self.store.pending(self.mode)
            or check(self.book, now, self.plan.limits)
            or check(active.budget(self, now), now, self.plan.limits)
        ):
            return False
        bar = int(now // five.PERIOD) * five.PERIOD
        needed = set(self.plan.pairs) & self.rules.keys()
        if not needed or not self.book["positions"].keys() <= needed:
            return False
        if any(
            not self.fresh(s) or not p.get("oco") or p.get("closing")
            for s, p in self.book["positions"].items()
        ):
            return False
        return all(
            s in self.scanner
            and self.scanner[s]["bar"] == bar
            and self.scanner[s]["version"] == self.version
            for s in needed
        )

    async def tick(self):
        await super().tick()
        if (
            self.state.get("recovering")
            and self.state["status"] == "paused"
            and self.recovery_ready(time.time())
        ):
            self.state.update(status="running", recovering=False)
            self.record("Cloud Testnet running after reconciliation and fresh 5m scan")

    async def command(self, action, symbol=None, plan=None):
        if action not in (
            "start",
            "resume",
            "pause",
            "stop",
            "emergency",
            "close",
            "close_all",
        ):
            raise ValueError("Cloud profile is locked")
        if action in ("start", "resume"):
            if self.store.pending(self.mode) or not self.recovery_ready(time.time()):
                raise ValueError("Wait for a verified cloud account and current scan")
            self.state.pop("review_required", None)
        if action in ("pause", "stop", "emergency", "start", "resume"):
            self.state["recovering"] = False
        await super().command(action, symbol, plan)

    async def scanner_command(self, action, profile=None):
        async with self.lock:
            if (
                action != "profile"
                or profile not in profiles.PROFILES
                or self.state["status"] != "paused"
                or self.state.get("recovering")
                or self.state.get("review_required")
                or self.book["positions"]
                or self.state.get("orders")
                or self.store.pending(self.mode)
                or not self.observer
                and not self.broker.verified
            ):
                raise ValueError("Pause and reconcile before switching")
            self.state["active_model"] = profile
            self.version = self.version.split("-")[0] + "-" + profile
            self.scan_time = 0
            self.scanner.clear()
            self.record(f"Testnet strategy selected: {profiles.PROFILES[profile]}")

    def snapshot(self):
        data = dict(
            super().snapshot(),
            cloud=True,
            allocation=self.book["initial"],
            cloud_profiles=profiles.PROFILES,
            recovering=self.state.get("recovering", False),
        )
        for row in data["scanner"]:
            symbol = row["symbol"]
            rules = self.rules.get(symbol, {})
            row["execution"] = dict(
                listed=symbol in self.plan.pairs and bool(rules),
                fresh=self.fresh(symbol),
                protected=bool(
                    rules.get("oco")
                    and {"MARKET", "STOP_LOSS", "LIMIT_MAKER"}
                    <= set(rules.get("types", []))
                ),
                minimum=rules.get("min_value"),
                suspended=bool(self.stats.get(row["strategy"], {}).get("suspended")),
                attempted=self.state.get("auto_trade_bar", 0) >= row["bar"],
                window=0 <= time.time() - row["bar"] <= five.MAX_AGE,
                ready=not self.store.failed and not self.state.get("review_required"),
                synced=self.broker.verified
                and time.time() - self.broker.last_sync <= 60,
            )
        return data

    def problems(self, now):
        issues = []
        if not 0 <= now - self.feed < 15:
            issues.append("market feed")
        if not 0 <= now - self.scan_time < 180 or not any(
            0 <= now - row["bar"] < 420 for row in self.scanner.values()
        ):
            issues.append("scanner")
        if not self.observer and (
            not self.broker.verified or now - self.broker.last_sync > 60
        ):
            issues.append("account verification")
        if self.state["status"] == "emergency":
            issues.append("emergency stop")
        if self.state.get("recovering"):
            issues.append("waiting for recovery")
        if self.state.get("review_required"):
            issues.append("review interrupted order")
        return issues
