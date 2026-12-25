import hashlib
import json
import time
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

DDL = [
    "CREATE TABLE IF NOT EXISTS books (mode TEXT PRIMARY KEY, body TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS audit (id TEXT PRIMARY KEY, mode TEXT NOT NULL, ts DOUBLE PRECISION NOT NULL, event TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS intents (cid TEXT PRIMARY KEY, mode TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL, result TEXT NOT NULL)",
]


def encode(data):
    return json.dumps(data, allow_nan=False, separators=(",", ":"))


def client_id(*parts):
    return "ms" + hashlib.sha256(encode(parts).encode()).hexdigest()[:30]


class Store:
    def __init__(self, url):
        self.engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
        self.pg = self.engine.dialect.name == "postgresql"
        self.db = self.engine.connect()
        self.failed = False
        self.file = None
        if not self.pg and self.engine.url.database not in (None, ":memory:"):
            import os

            self.file = open(self.engine.url.database + ".lockfile", "a+b")
            try:
                if os.name == "nt":
                    import msvcrt

                    self.file.seek(0)
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.close()
                raise RuntimeError("Another engine is running") from None
        with self.tx() as run:
            if (
                self.pg
                and not run("SELECT pg_try_advisory_lock(19202245)").scalar_one()
            ):
                raise RuntimeError("Engine already running")
            for query in DDL:
                run(query)

    @contextmanager
    def tx(self):
        if self.failed or self.db.invalidated:
            raise RuntimeError("Storage offline")
        try:
            with self.db.begin():
                yield lambda query, **params: self.db.execute(text(query), params)
        except Exception:
            self.failed = True
            raise

    def load(self, mode):
        with self.tx() as run:
            body = run("SELECT body FROM books WHERE mode=:m", m=mode).scalar()
            return json.loads(body) if body else None

    def save(self, mode, state, event="", settled=None):
        with self.tx() as run:
            run(
                "INSERT INTO books VALUES(:m,:b) ON CONFLICT(mode) DO UPDATE SET body=excluded.body",
                m=mode,
                b=encode(state),
            )
            if event:
                run(
                    "INSERT INTO audit VALUES(:id,:m,:t,:e)",
                    id=client_id(mode, time.time_ns(), event),
                    m=mode,
                    t=time.time(),
                    e=event,
                )
            if settled:
                run(
                    "UPDATE intents SET state='settled',result=:r WHERE cid=:c AND mode=:m",
                    c=settled[0],
                    r=encode(settled[1]),
                    m=mode,
                )

    def reserve(self, mode, cid, symbol, kind, intent=None):
        with self.tx() as run:
            return (
                run(
                    "INSERT INTO intents VALUES(:c,:m,:s,:k,'pending',:intent) ON CONFLICT(cid) DO NOTHING",
                    c=cid,
                    m=mode,
                    s=symbol,
                    k=kind,
                    intent=encode(intent or {}),
                ).rowcount
                == 1
            )

    def intent(self, mode, cid):
        with self.tx() as run:
            raw = run(
                "SELECT result FROM intents WHERE mode=:m AND cid=:c AND state='pending'",
                m=mode,
                c=cid,
            ).scalar_one()
            return json.loads(raw)

    def pending(self, mode):
        with self.tx() as run:
            return list(
                run(
                    "SELECT cid,symbol,kind FROM intents WHERE mode=:m AND state='pending'",
                    m=mode,
                )
            )

    def close(self):
        self.db.close()
        self.engine.dispose()
        if self.file:
            self.file.close()
