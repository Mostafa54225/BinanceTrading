"""Northflank runtime only. Resolve a linked addon and default to a keyless observer."""

import os
import sys

from argon2 import PasswordHasher
from sqlalchemy.engine import make_url


def database_url(raw):
    try:
        url = make_url(raw)
        if (
            url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}
            or not all((url.host, url.username, url.password, url.database))
            or set(url.query)
            - {"sslmode", "ssl", "connect_timeout", "application_name"}
        ):
            raise ValueError()
        tls = url.query.get("sslmode", "require")
        if tls not in ("require", "verify-ca", "verify-full"):
            raise ValueError()
        return url.set(
            drivername="postgresql+psycopg",
            query={"sslmode": tls, "connect_timeout": "12"},
        ).render_as_string(hide_password=False)
    except Exception:
        raise SystemExit(
            "Link the private PostgreSQL POSTGRES_URI with TLS enabled."
        ) from None


def configure(env):
    if env.get("MODE", "TESTNET") != "TESTNET" or any(
        env.get(name) for name in ("LIVE_KEY", "LIVE_SECRET", "LIVE_ACTIVATION")
    ):
        raise SystemExit("Only Binance Spot Testnet is supported.")
    observe = env.get("CLOUD_OBSERVE", "true").lower()
    keys = bool(env.get("TESTNET_KEY")), bool(env.get("TESTNET_SECRET"))
    if (observe, keys) not in {("true", (False, False)), ("false", (True, True))}:
        raise SystemExit(
            "Observer mode requires no keys. Authenticated Testnet requires both keys and CLOUD_OBSERVE=false."
        )
    uri = env.pop("POSTGRES_URI", None)
    if not uri:
        aliases = [
            k
            for k in env
            if k.startswith("NF_")
            and k.endswith("_POSTGRES_URI")
            and not k.endswith("_JDBC_POSTGRES_URI")
            and "EXTERNAL" not in k
        ]
        if len(aliases) == 1:
            uri = env.pop(aliases[0])
    db = database_url(uri)
    password = env.pop("DASHBOARD_PASSWORD", "")
    if not 16 <= len(password) <= 256:
        raise SystemExit(
            "Set DASHBOARD_PASSWORD as a runtime secret, 16 to 256 characters."
        )
    env.update(
        MERIDIAN_CLOUD="1",
        MERIDIAN_NORTHFLANK="1",
        MERIDIAN_LOCAL_NEWS="1",
        MODE="TESTNET",
        CAPITAL="1000",
        CLOUD_OBSERVE=observe,
        DATABASE_URL=db,
        # Argon2id uses the encoded parameters again on every login.
        PASSWORD_HASH=PasswordHasher(
            memory_cost=19456, time_cost=3, parallelism=1
        ).hash(password),
    )


if __name__ == "__main__":
    configure(os.environ)
    os.execv(sys.executable, [sys.executable, "-m", "scripts.supervise"])
