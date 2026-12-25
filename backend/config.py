from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

Pair = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{2,16}USDT$")]
Mode = Literal["PAPER", "BACKTEST", "TESTNET", "LIVE"]
Strategy = Literal[
    "Trend",
    "Reversion",
    "Breakout",
    "Momentum",
    "Scalp",
    "ML",
    "Channel",
    "Reclaim",
    "Recovery",
    "Sweep",
]


class Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, validate_default=True
    )


class Risk(Strict):
    risk: float = Field(0.005, gt=0, le=0.01)
    maximum: float = Field(0.01, gt=0, le=0.01)
    daily: float = Field(0.02, gt=0, le=0.1)
    weekly: float = Field(0.05, gt=0, le=0.2)
    drawdown: float = Field(0.1, gt=0, le=0.3)
    slots: int = Field(3, ge=1, le=10)
    asset: float = Field(0.15, gt=0, le=0.3)
    exposure: float = Field(0.50, gt=0, le=0.8)
    rr: float = Field(2, ge=2, le=6)
    streak: int = Field(3, ge=1, le=10)
    cooldown: int = Field(86400, ge=300, le=604800)
    aggregate: float = Field(0.015, gt=0, le=0.05)
    trailing: bool = True
    breakeven: bool = False
    partial: bool = False

    @model_validator(mode="after")
    def check(self):
        if (
            self.risk > min(self.aggregate, self.maximum)
            or self.asset > self.exposure
            or not self.daily <= self.weekly <= self.drawdown
        ):
            raise ValueError("inconsistent limits")
        return self


class Plan(Strict):
    pairs: list[Pair] = Field(default_factory=list, max_length=50)
    strategies: list[Strategy] = Field(
        default_factory=lambda: ["Trend", "Reversion", "Breakout", "Momentum"]
    )
    limits: Risk = Field(default_factory=Risk)
    min_score: float = Field(65, ge=0, le=100)
    min_volume: float = Field(10000000, gt=0)
    max_spread: float = Field(0.001, gt=0, le=0.005)
    fee: float = Field(0.001, gt=0, le=0.01)
    slip: float = Field(0.0005, ge=0, le=0.01)
    weights: tuple[float, float, float, float] = (35, 25, 25, 15)

    @model_validator(mode="after")
    def validate_weights(self):
        if min(self.weights) < 0 or sum(self.weights) != 100:
            raise ValueError("Score weights must total 100")
        return self


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", hide_input_in_errors=True
    )
    mode: Mode = "TESTNET"
    database_url: SecretStr = SecretStr("sqlite:///meridian.db")
    capital: float = Field(10000, gt=0, allow_inf_nan=False)
    password_hash: SecretStr = SecretStr("")
    secure_cookie: bool = True
    testnet_key: SecretStr = SecretStr("")
    testnet_secret: SecretStr = SecretStr("")
    live_key: SecretStr = SecretStr("")
    live_secret: SecretStr = SecretStr("")
    live_activation: str = ""
    telegram_token: SecretStr = SecretStr("")
    telegram_users: list[int] = []
    scan_batch: int = Field(8, ge=1, le=30)
    plan: Plan = Field(default_factory=Plan)

    def keys(self, mode):
        if mode == "LIVE":
            raise ValueError("Live trading disabled in Testnet build")
        if mode != "TESTNET":
            raise ValueError("Simulation has no credentials")
        key, secret = [
            getattr(self, mode.lower() + "_" + name).get_secret_value()
            for name in ("key", "secret")
        ]
        if not key or not secret:
            raise ValueError("Missing credentials")
        if mode == "TESTNET" and (
            key == self.live_key.get_secret_value()
            or secret == self.live_secret.get_secret_value()
        ):
            raise ValueError("Testnet credentials must be distinct")
        return key, secret
