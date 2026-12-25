"""Durable order intents. A missing or unverified response never permits resubmission."""

import hashlib
import time
from pathlib import Path

from .config import Plan
from .risk import buy, floor_step, portfolio, sell
from .storage import client_id, encode


def fingerprint(plan):
    return hashlib.sha256(
        encode(Plan.model_validate(plan.model_dump()).model_dump()).encode()
        + b"".join(
            Path(__file__).with_name(n + ".py").read_text(encoding="utf8").encode()
            for n in (
                "risk",
                "strategies",
                "execution",
                "engine",
                "exchange",
                "market",
                "backtest",
                "config",
                "performance",
            )
        )
    ).hexdigest()


def validated(cfg, plan, store):
    import json

    path = Path("validation.json")
    if (
        not path.is_file()
        or not plan.pairs
        or plan.limits.partial
        or plan.limits.breakeven
        or plan.limits.trailing
    ):
        return False
    proof = json.loads(path.read_text())
    paper = store.load("PAPER")
    version = fingerprint(plan)
    if (
        not paper
        or proof.get("version") != version
        or proof.get("approved") is not True
    ):
        return False
    for name in plan.strategies:
        if name in ("Scalp", "ML"):
            return False
        for pair in plan.pairs:
            sample = [
                p["net"]
                for p in paper["book"]["closed"]
                if p.get("version") == version
                and p["symbol"] == pair
                and p["strategy"] == name
            ]
            run_id = proof.get("reports", {}).get(pair, "")
            if (
                not run_id.startswith(pair + "-")
                or not run_id.replace("-", "").isalnum()
            ):
                return False
            report = json.loads((Path("reports") / run_id / "summary.json").read_text())
            if report["version"] != version or report["symbol"] != pair:
                return False
            folds = [fold["results"][name]["fixed_profit"] for fold in report["folds"]]
            if (
                len(sample) < 30
                or sum(sample) <= 0
                or len(folds) < 3
                or not all(isinstance(v, (float, int)) and 0 < v < 1e12 for v in folds)
            ):
                return False
    return bool(plan.strategies)


class Unverified(RuntimeError):
    pass


class Broker:
    def __init__(self, engine):
        self.e = engine
        self.verified = False
        self.last_sync = 0
        self.free = {}

    async def once(self, cid, symbol, kind, context=None, **kwargs):
        e = self.e
        if kwargs.get("side") == "BUY" and e.guard():
            raise Unverified("entry blocked")
        intent = dict(side=kwargs.get("side"), qty=kwargs.get("qty"), context=context)
        if not e.store.reserve(e.mode, cid, symbol, kind, intent):
            self.verified = False
            raise Unverified("duplicate or unresolved order")
        self.verified = False
        try:
            return await e.ex.submit(cid, symbol, kind=kind, **kwargs)
        except Exception:
            return await e.ex.lookup(symbol, cid, kind == "OCO")

    async def fills(self, symbol, order, side):
        if order["status"] not in (
            "FILLED",
            "EXPIRED",
            "CANCELED",
            "REJECTED",
            "EXPIRED_IN_MATCH",
        ):
            raise Unverified("nonterminal order")
        q = float(order["executedQty"])
        if not q:
            return 0, 0, 0
        trades = await self.e.ex.signed(
            "my_trades", symbol=symbol, order_id=order["orderId"], limit=1000
        )
        if abs(sum(float(t["qty"]) for t in trades) - q) > 1e-10:
            raise Unverified("missing fills")
        quote = sum(float(t["quoteQty"]) for t in trades)
        base_fee = fee = 0.0
        for tr in trades:
            if tr["isBuyer"] != (side == "BUY"):
                raise Unverified("side mismatch")
            asset = tr["commissionAsset"]
            if asset == "USDT":
                fee += float(tr["commission"])
            elif asset == symbol[:-4]:
                base_fee += float(tr["commission"])
            elif float(tr["commission"]):
                raise Unverified("disable external commission token")
        px = quote / q
        return (
            (q - base_fee if side == "BUY" else q + base_fee),
            px,
            fee + base_fee * px,
        )

    async def protect(self, s):
        e = self.e
        p = e.book["positions"][s]
        rules = e.rules[s]
        q = floor_step(p["qty"], rules["step"])
        cid = client_id(e.mode, s, p["opened"], "oco", p.get("generation", 0))
        order = await self.once(
            cid,
            s,
            "OCO",
            side="SELL",
            qty=q,
            rules=rules,
            reference=p["mark"],
            available=p["qty"],
            price=p["target"],
            stop=p["initial_stop"],
        )
        if order["listOrderStatus"] != "EXECUTING":
            raise Unverified("OCO missing")
        p.update(oco=cid, legs=[o["orderId"] for o in order["orders"]], covered=q)
        e.record(f"{s} protective OCO acknowledged", (cid, order))

    async def enter(self, sig, q, cid):
        e = self.e
        s = sig["symbol"]
        if (
            not self.verified
            or time.time() - self.last_sync > 60
            or not e.rules[s]["oco"]
        ):
            raise Unverified("entry guard")
        order = await self.once(
            cid,
            s,
            "MARKET",
            side="BUY",
            context=sig,
            qty=q,
            rules=e.rules[s],
            reference=sig["entry"],
            available=self.free["USDT"],
        )
        filled, px, fee = await self.fills(s, order, "BUY")
        if not filled:
            e.record(f"{s} no fill", (cid, order))
            return
        buy(e.book, sig, filled, px, fee, time.time())
        e.record(f"BUY {s} filled {filled} @ {px}", (cid, order))
        await self.protect(s)

    async def refresh_exit(self, s):
        e = self.e
        p = e.book["positions"][s]
        if not p.get("oco"):
            raise Unverified("unprotected position")
        for oid in p["legs"]:
            order = await e.ex.signed("get_order", symbol=s, order_id=oid)
            if not float(order["executedQty"]) or str(oid) in p.get("processed", []):
                continue
            q, px, fee = await self.fills(s, order, "SELL")
            reason = "target" if order["type"] == "LIMIT_MAKER" else "stop"
            sell(e.book, s, q, px, fee, time.time(), reason, e.plan.limits)
            p.setdefault("processed", []).append(str(oid))
            if s in e.book["positions"] and p["qty"] < e.rules[s]["step"]:
                e.state.setdefault("dust", {})[s] = p["qty"]
                e.book["closed"].append(
                    dict(p, time=time.time(), reason=reason, exit=px)
                )
                del e.book["positions"][s]
            e.record(f"SELL {s} {reason} filled {q} @ {px}")
            if s not in e.book["positions"]:
                return

    async def close(self, s, reason):
        e = self.e
        p = e.book["positions"][s]
        self.verified = False
        await e.ex.cancel(s, p["oco"], True)
        await self.refresh_exit(s)
        if s not in e.book["positions"]:
            return
        p["closing"] = True
        p.pop("oco")
        e.record(s + " OCO cancelled for " + reason)
        account = await e.ex.signed("get_account")
        free = next(
            float(v["free"]) for v in account["balances"] if v["asset"] == s[:-4]
        )
        qty = floor_step(min(p["qty"], free), e.rules[s]["step"])
        cid = client_id(e.mode, s, p["opened"], "sell", p.get("generation", 0))
        order = await self.once(
            cid,
            s,
            "MARKET",
            side="SELL",
            qty=qty,
            rules=e.rules[s],
            reference=p["mark"],
            available=free,
        )
        q, px, fee = await self.fills(s, order, "SELL")
        if q:
            sell(e.book, s, q, px, fee, time.time(), reason, e.plan.limits)
        if s in e.book["positions"]:
            p["generation"] = p.get("generation", 0) + 1
            p["closing"] = False
        e.record(f"SELL {s} {reason} filled {q} @ {px}", (cid, order))
        if s in e.book["positions"]:
            await self.protect(s)

    async def resolve(self, cid, s, kind):
        """Recover provable fills after an interrupted submission, without a second POST."""
        e = self.e
        order = await e.ex.lookup(s, cid, kind == "OCO")
        intent = e.store.intent(e.mode, cid)
        p = e.book["positions"].get(s)
        if kind == "OCO":
            if (
                not p
                or order.get("listClientOrderId") != cid
                or order.get("symbol") != s
                or len(order.get("orders", [])) != 2
                or order.get("listOrderStatus") not in ("EXECUTING", "ALL_DONE")
            ):
                raise Unverified("cannot verify OCO")
            p.update(
                oco=cid,
                legs=[o["orderId"] for o in order["orders"]],
                covered=intent["qty"],
            )
        else:
            side = intent.get("side")
            if (
                side not in ("BUY", "SELL")
                or order.get("side") != side
                or order.get("symbol") != s
                or order.get("clientOrderId") != cid
                or abs(float(order["origQty"]) - intent["qty"]) > 1e-12
            ):
                raise Unverified("intent mismatch")
            q, px, fee = await self.fills(s, order, side)
            when = order["updateTime"] / 1000
            if side == "BUY" and q:
                if p or not intent["context"]:
                    raise Unverified("entry context")
                buy(e.book, intent["context"], q, px, fee, when)
            elif side == "SELL":
                if not p or not p.get("closing"):
                    raise Unverified("exit context")
                if q:
                    sell(e.book, s, q, px, fee, when, "reconciled", e.plan.limits)
                p.update(closing=False, generation=p.get("generation", 0) + 1)
        e.record(f"Reconciled {kind} {s} {cid}", (cid, order))

    async def sync(self):
        e = self.e
        self.verified = False
        await e.ex.clock()
        account = await e.ex.signed("get_account")
        if not account["canTrade"] or account["accountType"] != "SPOT":
            raise Unverified("account")
        if float(account["commissionRates"]["taker"]) > e.plan.fee:
            raise Unverified("commission")
        self.free = {x["asset"]: float(x["free"]) for x in account["balances"]}
        totals = {
            x["asset"]: float(x["free"]) + float(x["locked"])
            for x in account["balances"]
        }
        if e.state.setdefault("uid", account["uid"]) != account["uid"]:
            raise Unverified("account changed")
        orders = await e.ex.signed("get_open_orders")
        for cid, s, k in e.store.pending(e.mode):
            if not e.state.get("funded"):
                raise Unverified("missing ledger")
            await self.resolve(cid, s, k)
        if not e.state.get("funded"):
            if orders or self.free.get("USDT", 0) <= 0:
                raise Unverified("initial state")
            e.state["book"] = portfolio(self.free["USDT"])
            e.state["funded"] = True
        for s, p in list(e.book["positions"].items()):
            if (
                not p.get("oco")
                and not p.get("closing")
                and not any(o["symbol"] == s for o in orders)
                and self.free.get(s[:-4], 0) >= p["qty"]
                and abs(self.free["USDT"] - e.book["cash"]) < 0.01
            ):
                await self.protect(s)
                raise Unverified("protection restored; verify again")
            await self.refresh_exit(s)
        if abs(self.free["USDT"] - e.book["cash"]) > 0.01:
            raise Unverified("cash mismatch")
        expected = set()
        for s, p in e.book["positions"].items():
            if (
                totals.get(s[:-4], 0) + 1e-10 < p["qty"]
                or abs(p["covered"] - p["qty"]) >= e.rules[s]["step"]
            ):
                raise Unverified("inventory mismatch")
            expected.update((s, o) for o in p["legs"])
        if {(o["symbol"], o["orderId"]) for o in orders} != expected:
            raise Unverified("unexpected or missing orders")
        symbols = set(e.book["positions"]) | set(e.plan.pairs)
        for s in symbols:
            recent = await e.ex.signed("my_trades", symbol=s, limit=20)
            e.state.setdefault("recent", {})[s] = [t["id"] for t in recent]
        e.state["orders"] = [
            {k: o[k] for k in ("symbol", "side", "type", "price", "origQty", "status")}
            for o in orders
        ]
        e.record("Exchange synchronized" if not self.last_sync else "")
        self.last_sync = time.time()
        self.verified = True
