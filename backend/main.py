import asyncio
import json
import os
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
import psutil
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, SecretStr

from . import chart
from .cloud import CloudEngine, CloudSettings
from .config import Mode, Pair, Plan, Settings, Strict
from .engine import Engine
from .practice import TestnetEngine
from .storage import Store
from .telegram import Telegram


class Login(Strict):
    password: SecretStr = Field(max_length=256)


class Command(Strict):
    action: Literal[
        "start",
        "pause",
        "resume",
        "stop",
        "emergency",
        "close",
        "close_all",
        "settings",
        "mode",
        "run",
        "practice",
        "end_practice",
        "auto_5m",
        "profile",
        "hourly",
    ]
    mode: Mode | None = None
    symbol: Pair | None = None
    plan: Plan | None = None
    profile: (
        Literal[
            "channel",
            "momentum",
            "rsi",
            "pullback",
            "adaptive",
            "combined",
            "news",
            "grid",
            "mean",
            "scalp",
            "hybrid",
        ]
        | None
    ) = None
    confirm: bool = False


def create_app(cfg=None, online=True):
    cfg = cfg or (CloudSettings() if os.getenv("MERIDIAN_CLOUD") == "1" else Settings())
    cloud = isinstance(cfg, CloudSettings)
    sessions = {}
    hits = defaultdict(deque)
    last_sweep = 0.0
    gate = asyncio.Lock()
    password_gate = asyncio.Lock()
    ph = PasswordHasher()

    @asynccontextmanager
    async def lifespan(app):
        nonlocal engine
        store = Store(cfg.database_url.get_secret_value())
        telegram = Telegram(cfg, lambda: engine)
        cls = (
            CloudEngine if cloud else TestnetEngine if cfg.mode == "TESTNET" else Engine
        )
        engine = cls(cfg, store, notify=telegram.notify)
        app.state.engine = engine
        if online:
            if not cfg.password_hash.get_secret_value():
                raise RuntimeError(
                    "Configure an Argon2 password with python -m scripts.setup before starting"
                )
            telegram.start()
            engine.start()
            if cloud and os.getenv("MERIDIAN_LOCAL_NEWS") == "1":
                from scripts import cloud_news

                engine.tasks.append(asyncio.create_task(cloud_news.run()))
        try:
            # Chart requests never share credentials, headers or transport with the broker.
            async with httpx.AsyncClient(timeout=10) as chart_client:
                app.state.chart_client = chart_client
                yield
        finally:
            await engine.shutdown()
            await telegram.stop()
            store.close()

    engine = None
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security(request: Request, call_next):
        nonlocal last_sweep
        path = request.url.path
        now = time.time()
        if path.startswith("/api/"):
            if now - last_sweep >= 60:
                last_sweep = now
                for key in list(hits):
                    if not hits[key] or hits[key][-1] < now - 60:
                        del hits[key]
            if int(request.headers.get("content-length", "0")) > 32768:
                return Response(status_code=413)
            login = path == "/api/login"
            ip = request.client.host if request.client else "local"
            bucket = hits[ip, login]
            while bucket and bucket[0] < now - 60:
                bucket.popleft()
            if len(bucket) >= (6 if login else 200):
                return Response(status_code=429)
            bucket.append(now)
            if request.method == "POST" and (
                request.headers.get("x-meridian") != "1"
                or request.headers.get("sec-fetch-site") == "cross-site"
            ):
                return Response(status_code=403)
            for token, (expiry, last) in list(sessions.items()):
                if now > expiry or now - last > 1800:
                    sessions.pop(token, None)
            if not login:
                sid = request.cookies.get("sid")
                if sid not in sessions:
                    return Response(status_code=401)
                sessions[sid] = (sessions[sid][0], now)
        res = await call_next(request)
        res.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
            }
        )
        return res

    @app.exception_handler(Exception)
    async def error(request, exc):
        return JSONResponse({"detail": "Service unavailable"}, 503)

    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Invalid input"}, 422)

    @app.get("/health")
    async def health():
        if (
            engine.store.failed
            or time.time() - engine.heartbeat > 120
            or any(t.done() for t in engine.tasks)
        ):
            raise HTTPException(503)
        return {"ok": True}

    if cloud:

        @app.get("/ready")
        async def ready():
            await health()
            problems = engine.problems(time.time())
            return JSONResponse(
                {"ok": not problems, "issues": problems},
                503 if problems else 200,
                headers={"X-Meridian-Build": "testnet-1000-1"}
                if os.getenv("MERIDIAN_NORTHFLANK") == "1"
                else None,
            )

        @app.get("/stock-watch.json")
        async def cloud_watch():
            path = Path("/watch/stock-watch.json")
            if not path.is_file():
                path = Path("frontend/dist/stock-watch.json")
            return FileResponse(path, media_type="application/json")

    @app.post("/api/login")
    async def login(body: Login, response: Response):
        try:
            # Bound concurrent Argon2 memory usage on small hosts.
            async with password_gate:
                await asyncio.to_thread(
                    ph.verify,
                    cfg.password_hash.get_secret_value(),
                    body.password.get_secret_value(),
                )
        except (VerificationError, ValueError):
            engine.store.save(engine.mode, engine.state, "Login failed")
            raise HTTPException(401) from None
        sid = secrets.token_urlsafe(36)
        sessions[sid] = (time.time() + 28800, time.time())
        response.set_cookie(
            "sid",
            sid,
            httponly=True,
            samesite="strict",
            secure=cfg.secure_cookie,
            max_age=28800,
        )
        engine.store.save(engine.mode, engine.state, "Login")
        return {"ok": True}

    @app.post("/api/logout")
    async def logout(request: Request, response: Response):
        sessions.pop(request.cookies.get("sid"), None)
        response.delete_cookie("sid")
        engine.store.save(engine.mode, engine.state, "Logout")
        return {"ok": True}

    @app.get("/api/state")
    async def snapshot():
        return dict(
            engine.snapshot(),
            cpu=psutil.cpu_percent(),
            memory=psutil.virtual_memory().percent,
            live=False,
            chart_stream=True,
            chart_sources=["spot", "testnet"] if engine.mode == "TESTNET" else ["spot"],
            server_time=time.time(),
            job=bool(engine.job and not engine.job.done()),
        )

    def chart_allowed(owner, symbol):
        # Reference markets remain read-only, independent of order eligibility.
        return symbol in owner.rules or (
            cloud and (symbol in ("BTCUSDT", "ETHUSDT") or symbol in owner.plan.pairs)
        )

    def chart_engine(symbol: Pair, source: chart.Source):
        if (
            engine.mode == "BACKTEST"
            or not chart_allowed(engine, symbol)
            or (source == "testnet" and engine.mode != "TESTNET")
        ):
            raise HTTPException(404)
        return engine

    @app.get("/api/chart")
    async def chart_history(
        symbol: Pair, interval: chart.Interval = "5m", source: chart.Source = "spot"
    ):
        chart_engine(symbol, source)
        candles, _ = await chart.snapshot(
            app.state.chart_client, symbol, interval, source
        )
        return candles

    @app.get("/api/chart/stream")
    async def chart_stream(
        request: Request,
        symbol: Pair,
        interval: chart.Interval = "5m",
        source: chart.Source = "spot",
    ):
        owner = chart_engine(symbol, source)
        sid = request.cookies["sid"]

        def active():
            expiry, last = sessions.get(sid, (0, 0))
            now = time.time()
            return (
                owner is engine
                and now < expiry
                and now - last < 1800
                and chart_allowed(owner, symbol)
            )

        return StreamingResponse(
            chart.stream(app.state.chart_client, symbol, interval, active, source),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.get("/api/study")
    async def study():
        import csv

        root = Path("reports/extended")
        if not all(
            (root / name).exists()
            for name in ("basket.json", "holdout.csv", "selection.json")
        ):
            return None
        with (root / "holdout.csv").open(encoding="utf8") as handle:
            rows = [
                dict(
                    strategy=r["strategy"],
                    mean=float(r["mean"]),
                    stress=float(r["stress_mean"]),
                    positive=int(r["positive_pairs"]),
                    trades=int(r["trades"]),
                )
                for r in csv.DictReader(handle)
            ]
        basket = json.loads((root / "basket.json").read_text())
        pick = json.loads((root / "selection.json").read_text())
        return dict(rows=rows, basket=basket, leader=pick["leader"])

    @app.get("/api/reports")
    async def reports():
        paths = sorted(
            Path("reports").glob("*/summary.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        result = []
        for path in paths:
            report = json.loads(path.read_text())
            if report.get("version") and not any(
                r["symbol"] == report["symbol"] for r in result
            ):
                result.append(report)
            if len(result) == 8:
                break
        return result

    async def research(e, s):
        from .backtest import run

        try:
            await asyncio.to_thread(run, s, e.plan)
            e.record("Replay completed " + s)
        except Exception as exc:
            e.record("Replay failed " + type(exc).__name__)

    @app.post("/api/control")
    async def control(body: Command):
        nonlocal engine
        a = body.action
        if a == "profile":
            if not cloud or not body.confirm:
                raise HTTPException(409)
            try:
                async with gate:
                    await engine.scanner_command(a, body.profile)
            except ValueError:
                raise HTTPException(
                    409, "Pause and reconcile before switching"
                ) from None
            return {"ok": True}
        if cloud and a in (
            "mode",
            "settings",
            "auto_5m",
            "hourly",
            "practice",
            "end_practice",
            "run",
        ):
            raise HTTPException(409, "Cloud Testnet profile locked")
        if body.profile is not None and a != "auto_5m":
            raise HTTPException(409, "Profiles require Testnet scanner selection")
        if (
            a
            in (
                "close",
                "close_all",
                "mode",
                "start",
                "settings",
                "practice",
                "end_practice",
                "auto_5m",
                "hourly",
            )
            and not body.confirm
        ):
            raise HTTPException(409)
        try:
            if a == "emergency":
                await engine.command(a)
                return {"ok": True}
            async with gate:
                if (
                    a in ("practice", "end_practice", "auto_5m", "hourly")
                    and engine.mode != "TESTNET"
                ):
                    raise ValueError("Testnet only")
                if a == "auto_5m" and body.profile is not None:
                    await engine.scanner_command(a, body.profile)
                elif a == "mode":
                    if (
                        not body.mode
                        or body.mode == "LIVE"
                        or engine.mode == "LIVE"
                        or engine.book["positions"]
                        or engine.state.get("practice")
                        or engine.store.pending(engine.mode)
                        or engine.state["status"] != "stopped"
                        or engine.job
                        and not engine.job.done()
                    ):
                        raise ValueError("mode locked")
                    cls = TestnetEngine if body.mode == "TESTNET" else Engine
                    new = cls(cfg, engine.store, body.mode, engine.notify)
                    if new.state["status"] != "emergency":
                        new.state["status"] = "paused"
                    await engine.shutdown()
                    engine = new
                    app.state.engine = engine
                    if online:
                        engine.start()
                    engine.record("Mode changed")
                elif a == "run":
                    if (
                        engine.mode != "BACKTEST"
                        or not body.symbol
                        or engine.job
                        and not engine.job.done()
                    ):
                        raise ValueError("busy")
                    engine.job = asyncio.create_task(research(engine, body.symbol))
                    engine.record("Replay started " + body.symbol)
                else:
                    await engine.command(a, body.symbol, body.plan)
        except (ValueError, RuntimeError, KeyError):
            raise HTTPException(409, "Operation blocked") from None
        return {"ok": True}

    if Path("frontend/dist").is_dir():
        app.mount("/", StaticFiles(directory="frontend/dist", html=True))
    return app


app = create_app()
