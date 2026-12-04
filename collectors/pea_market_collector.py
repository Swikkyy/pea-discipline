"""NIVEAU 1 — Collecte des données de marché PEA via yfinance."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from config import HISTORY_PERIOD, WATCHLIST, Asset


@dataclass
class AssetSnapshot:
    ticker: str
    name: str
    kind: str
    price: float
    mm50: Optional[float]
    mm200: Optional[float]
    rsi14: Optional[float]
    vol30: Optional[float]      # volatilité annualisée en %
    change_1d: Optional[float]  # %
    change_1m: Optional[float]  # %
    last_date: str


def compute_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """RSI de Wilder."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def _clean(value) -> Optional[float]:
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


def build_snapshot(asset: Asset, close: pd.Series) -> AssetSnapshot:
    close = close.dropna()
    if len(close) < 30:
        raise ValueError(f"historique insuffisant ({len(close)} séances)")

    price = float(close.iloc[-1])
    mm50 = close.rolling(50).mean().iloc[-1] if len(close) >= 50 else None
    mm200 = close.rolling(200).mean().iloc[-1] if len(close) >= 200 else None
    rsi = compute_rsi(close).iloc[-1]

    log_ret = (close / close.shift(1)).apply(math.log).dropna()
    vol30 = log_ret.tail(30).std() * math.sqrt(252) * 100 if len(log_ret) >= 20 else None

    chg_1d = (price / close.iloc[-2] - 1) * 100 if len(close) >= 2 else None
    chg_1m = (price / close.iloc[-22] - 1) * 100 if len(close) >= 22 else None

    return AssetSnapshot(
        ticker=asset.ticker, name=asset.name, kind=asset.kind, price=price,
        mm50=_clean(mm50), mm200=_clean(mm200), rsi14=_clean(rsi), vol30=_clean(vol30),
        change_1d=_clean(chg_1d), change_1m=_clean(chg_1m),
        last_date=close.index[-1].strftime("%Y-%m-%d"),
    )


def collect_market(watchlist: list[Asset] | None = None) -> tuple[list[AssetSnapshot], list[str]]:
    """Retourne (snapshots, erreurs). Une erreur sur un ticker n'arrête pas le reste."""
    import yfinance as yf  # import tardif

    snapshots: list[AssetSnapshot] = []
    errors: list[str] = []
    for asset in watchlist or WATCHLIST:
        try:
            hist = yf.Ticker(asset.ticker).history(
                period=HISTORY_PERIOD, interval="1d", auto_adjust=True
            )
            if hist is None or hist.empty or "Close" not in hist:
                raise ValueError("aucune donnée renvoyée par yfinance")
            snapshots.append(build_snapshot(asset, hist["Close"]))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"[market] {asset.ticker}: {type(exc).__name__}: {exc}")
    return snapshots, errors
