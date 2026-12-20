"""Historical candles for the feasibility analysis (public market data only)."""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from typing import Callable

from .http import Transport, request_json, urllib_transport

# Public, key-less market-data mirror of Binance spot.
KLINES_URL = "https://data-api.binance.vision/api/v3/klines"
MAX_PER_CALL = 1000
MINUTE_MS = 60_000


@dataclass(frozen=True)
class Candle:
    open_time_ms: int
    close: float


def fetch_minute_closes(
    symbol: str,
    minutes: int,
    *,
    end_ms: int,
    transport: "Transport | None" = None,
    sleep: "Callable[[float], None] | None" = None,
) -> "list[Candle]":
    """Return up to ``minutes`` one-minute candles ending at ``end_ms``.

    Candles come back oldest first and de-duplicated.  Gaps (minutes with no
    trades are still reported by the exchange, so gaps mean missing data) are
    left as they are; callers can check the timestamps.
    """
    if minutes < 1:
        raise ValueError("minutes must be >= 1")
    transport = transport or urllib_transport()
    kwargs = {"sleep": sleep} if sleep else {}
    start_ms = end_ms - minutes * MINUTE_MS
    candles: "dict[int, Candle]" = {}
    cursor = start_ms
    while cursor < end_ms:
        query = urllib.parse.urlencode(
            {
                "symbol": symbol.upper(),
                "interval": "1m",
                "startTime": cursor,
                "endTime": end_ms,
                "limit": MAX_PER_CALL,
            }
        )
        rows = request_json(transport, "GET", f"{KLINES_URL}?{query}", retries=3, **kwargs)
        if not isinstance(rows, list):
            raise ValueError(f"respuesta inesperada de velas: {str(rows)[:200]}")
        if not rows:
            break
        for row in rows:
            open_ms = int(row[0])
            candles[open_ms] = Candle(open_time_ms=open_ms, close=float(row[4]))
        last_open = int(rows[-1][0])
        next_cursor = last_open + MINUTE_MS
        if next_cursor <= cursor:
            break
        cursor = next_cursor
        if len(rows) < MAX_PER_CALL:
            break
    return [candles[k] for k in sorted(candles)]
