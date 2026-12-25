"""Only Binance Spot endpoints. Private calls are unavailable in simulation."""

import asyncio
import logging
import re
import time
from decimal import Decimal

import httpx
from binance_common.constants import (
    SPOT_REST_API_MARKET_URL,
    SPOT_REST_API_TESTNET_URL,
)

from .download import frame
from .risk import floor_step

for logger in ("binance_common", "binance_sdk_spot", "httpx", "httpcore", "urllib3"):
    logging.getLogger(logger).setLevel(logging.CRITICAL + 1)


def filters(meta):
    fs = {x["filterType"]: x for x in meta["filters"]}
    lot = fs["LOT_SIZE"]
    market = fs.get("MARKET_LOT_SIZE", lot)
    value = fs.get("NOTIONAL", fs.get("MIN_NOTIONAL", {}))
    price = fs["PRICE_FILTER"]
    return dict(
        step=max(float(lot["stepSize"]), float(market["stepSize"])),
        tick=float(price["tickSize"]),
        min_price=float(price["minPrice"]),
        max_price=float(price["maxPrice"]),
        min_qty=max(float(lot["minQty"]), float(market["minQty"])),
        max_qty=min(float(lot["maxQty"]), float(market["maxQty"]) or 1e30),
        min_value=float(value.get("minNotional", 0)),
        max_value=float(value.get("maxNotional", 1e30)),
        oco=meta.get("ocoAllowed", False),
        types=meta["orderTypes"],
        trailing=fs.get("TRAILING_DELTA", {}),
    )


def eligible(m):
    return (
        m["status"] == "TRADING"
        and m["quoteAsset"] == "USDT"
        and m["isSpotTradingAllowed"]
        and re.fullmatch("[A-Z0-9]{2,16}USDT", m["symbol"])
        and not re.search(r"(UP|DOWN|BULL|BEAR|[235][LS])$", m["baseAsset"])
        and m["baseAsset"]
        not in {"USDC", "FDUSD", "TUSD", "DAI", "USDP", "USDE", "USD1", "BUSD"}
    )


def liquidity(book, notional):
    bids, asks = book["bids"], book["asks"]
    bid, ask = float(bids[0][0]), float(asks[0][0])
    if not 0 < bid <= ask:
        raise ValueError("crossed book")
    volumes = []
    impact = 0.0
    for rows, top in ((bids, bid), (asks, ask)):
        value = qty = total = 0.0
        for price, q in rows:
            price = float(price)
            amount = price * float(q)
            if abs(price / top - 1) < 0.005:
                total += amount
            take = min(notional - value, amount)
            value += take
            qty += take / price
        if value < notional * 0.999999:
            raise ValueError("thin book")
        impact = max(impact, abs(value / qty / top - 1))
        volumes.append(total)
    return dict(
        bid=bid,
        ask=ask,
        spread=ask / bid - 1,
        depth=min(volumes),
        slip=impact,
        imbalance=(volumes[0] - volumes[1]) / sum(volumes),
    )


class CompactTestnet:
    """Use the Binance SDK transport without importing the full model registry."""

    routes = {
        "get_account": ("GET", "account"),
        "get_open_orders": ("GET", "openOrders"),
        "my_trades": ("GET", "myTrades"),
        "get_order": ("GET", "order"),
        "get_order_list": ("GET", "orderList"),
        "delete_order": ("DELETE", "order"),
        "delete_order_list": ("DELETE", "orderList"),
        "new_order": ("POST", "order"),
        "order_list_oco": ("POST", "orderList/oco"),
    }

    def __init__(self, config):
        self.config = config

    def request(self, method, params):
        import requests
        from binance_common.utils import send_request

        verb, resource = self.routes[method]
        if self.config.base_path != "https://testnet.binance.vision":
            raise RuntimeError("Testnet required")
        # A private request must never follow a redirect with API headers.
        with requests.Session() as session:
            session.max_redirects = 0
            return send_request(
                session,
                self.config,
                method=verb,
                path="/api/v3/" + resource,
                payload=params,
                is_signed=True,
            ).data()


class Exchange:
    def __init__(self, cfg, mode):
        if mode not in ("TESTNET", "PAPER", "BACKTEST"):
            raise ValueError("Live trading disabled")
        self.mode = mode
        self.public = httpx.AsyncClient(
            base_url=SPOT_REST_API_TESTNET_URL
            if mode == "TESTNET"
            else SPOT_REST_API_MARKET_URL,
            timeout=12,
        )
        self.api = None
        self.entry_allowed = None
        if (
            mode == "TESTNET"
            and cfg
            and (
                cfg.testnet_key.get_secret_value()
                or cfg.testnet_secret.get_secret_value()
            )
        ):
            k, s = cfg.keys(mode)
            # The public observer only needs HTTP and market constants.
            from binance_common.configuration import ConfigurationRestAPI

            config = ConfigurationRestAPI(
                api_key=k,
                api_secret=s,
                base_path=SPOT_REST_API_TESTNET_URL,
                retries=0,
                timeout=12000,
            )
            self.api = CompactTestnet(config)
        self.lock = asyncio.Lock()
        self.ready = 0.0
        self.skew = None

    async def pace(self, weight):
        async with self.lock:
            while self.ready > time.monotonic():
                await asyncio.sleep(max(0, self.ready - time.monotonic()))
            self.ready = time.monotonic() + weight / 30

    async def get(self, path, weight=2, **params):
        await self.pace(weight)
        res = await self.public.get("/api/v3/" + path, params=params)
        if res.status_code in (418, 429):
            self.ready = time.monotonic() + float(res.headers.get("Retry-After", 120))
        res.raise_for_status()
        return res.json()

    async def candles(self, symbol, interval, limit):
        raw = await self.get("klines", symbol=symbol, interval=interval, limit=limit)
        return frame([r for r in raw if r[6] < time.time() * 1000 + (self.skew or 0)])

    async def clock(self):
        await self.pace(1)
        before = time.time()
        server = (await self.get("time", 0))["serverTime"]
        after = time.time()
        self.skew = server - 500 * (after + before)
        if abs(self.skew) > 800 or after - before > 3:
            raise RuntimeError("Clock unsafe")

    async def signed(self, method, **params):
        if self.mode != "TESTNET" or self.api is None:
            raise RuntimeError("simulation")
        await self.pace(80 if method == "get_open_orders" else 20)
        if (
            params.get("side") == "BUY"
            and self.entry_allowed
            and not self.entry_allowed(params["symbol"])
        ):
            raise RuntimeError("entry no longer allowed")
        try:
            return await asyncio.to_thread(self.api.request, method, params)
        except Exception as e:
            if type(e).__name__ in ("TooManyRequestsError", "RateLimitBanError"):
                self.ready = time.monotonic() + 180
            raise RuntimeError("Spot " + method + " " + type(e).__name__) from None

    async def lookup(self, symbol, cid, oco=False):
        if oco:
            return await self.signed("get_order_list", orig_client_order_id=cid)
        return await self.signed("get_order", symbol=symbol, orig_client_order_id=cid)

    async def cancel(self, symbol, cid, oco=False):
        return await self.signed(
            "delete_order_list" if oco else "delete_order",
            symbol=symbol,
            **({"list_client_order_id": cid} if oco else {"orig_client_order_id": cid}),
        )

    async def submit(
        self,
        cid,
        symbol,
        side,
        qty,
        kind,
        rules,
        reference,
        available,
        price=None,
        stop=None,
        delta=None,
    ):
        if side not in ("BUY", "SELL") or kind not in (
            "LIMIT",
            "MARKET",
            "STOP_LOSS",
            "TAKE_PROFIT",
            "OCO",
        ):
            raise ValueError("unsupported")
        if (
            qty <= 0
            or qty != floor_step(qty, rules["step"])
            or not rules["min_qty"] <= qty <= rules["max_qty"]
        ):
            raise ValueError("quantity")
        if (qty if side == "SELL" else qty * (price or reference)) > available:
            raise ValueError("balance")
        for p in (reference, price, stop):
            if p is None:
                continue
            if not rules["min_value"] <= qty * p <= rules["max_value"]:
                raise ValueError("notional")
        for p in (price, stop):
            if p is not None and (
                floor_step(p, rules["tick"]) != p
                or not rules["min_price"] <= p <= rules["max_price"]
            ):
                raise ValueError("price")
        args = dict(symbol=symbol, side=side, quantity=format(Decimal(str(qty)), "f"))
        if kind == "OCO":
            if not rules["oco"] or side != "SELL" or not stop < reference < price:
                raise ValueError("oco")
            return await self.signed(
                "order_list_oco",
                **args,
                list_client_order_id=cid,
                above_type="LIMIT_MAKER",
                above_price=price,
                below_type="STOP_LOSS",
                below_stop_price=stop,
            )
        if kind not in rules["types"]:
            raise ValueError("order type")
        if kind == "LIMIT":
            if not price:
                raise ValueError("limit")
            args.update(price=price, time_in_force="GTC")
        if kind in ("STOP_LOSS", "TAKE_PROFIT"):
            if not (stop or delta):
                raise ValueError("trigger")
            if stop:
                args["stop_price"] = stop
            if delta:
                direction = (
                    "Above" if (side == "BUY") == (kind == "STOP_LOSS") else "Below"
                )
                limits = rules["trailing"]
                if (
                    not limits["minTrailing" + direction + "Delta"]
                    <= delta
                    <= limits["maxTrailing" + direction + "Delta"]
                ):
                    raise ValueError("delta")
                args["trailing_delta"] = delta
        return await self.signed(
            "new_order",
            **args,
            type=kind,
            new_client_order_id=cid,
            new_order_resp_type="FULL",
        )
