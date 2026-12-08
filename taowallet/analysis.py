"""Measure what a round trip really costs on ChangeNOW, at executable quotes."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Sequence

from .changenow import ChangeNow, ChangeNowError
from .scalping import OracleResult, RoundTrip, WindowStats, oracle_upper_bound, window_stats


@dataclass(frozen=True)
class RoundTripRow:
    quote: str
    amount: Decimal
    trip: "RoundTrip | None"
    speed_minutes: "str | None" = None
    error: "str | None" = None


def measure_round_trip(client: ChangeNow, base: str, quote: str, amount: "Decimal | str | float") -> "tuple[RoundTrip, str | None]":
    """Quote base -> quote and then that exact amount back to base."""
    out = client.estimate(amount, base, quote)
    back = client.estimate(out.amount_out, quote, base)
    trip = RoundTrip(
        base=base.lower(),
        quote=quote.lower(),
        amount_in=float(out.amount_in),
        quote_out=float(out.amount_out),
        amount_back=float(back.amount_out),
    )
    return trip, out.speed_minutes


def measure_many(
    client: ChangeNow,
    base: str,
    quotes: Iterable[str],
    amounts: Iterable["Decimal | str | float"],
) -> "list[RoundTripRow]":
    rows = []
    for quote in quotes:
        for amount in amounts:
            amount = Decimal(str(amount))
            try:
                trip, speed = measure_round_trip(client, base, quote, amount)
                rows.append(RoundTripRow(quote=quote, amount=amount, trip=trip, speed_minutes=speed))
            except (ChangeNowError, ValueError) as exc:
                rows.append(RoundTripRow(quote=quote, amount=amount, trip=None, error=str(exc)))
    return rows


def best_row(rows: Sequence[RoundTripRow]) -> "RoundTripRow | None":
    ok = [r for r in rows if r.trip is not None]
    return min(ok, key=lambda r: r.trip.loss) if ok else None


@dataclass(frozen=True)
class Scenario:
    """A venue described only by what it costs and how late it fills."""

    name: str
    leg_cost: float
    delay_bars: int


@dataclass(frozen=True)
class HistoryReport:
    bars: int
    first_price: float
    last_price: float
    windows: "list[WindowStats]"
    oracles: "list[tuple[Scenario, OracleResult]]"


def history_report(
    closes: Sequence[float],
    *,
    round_trip_cost: float,
    horizons: Sequence[int],
    scenarios: Sequence[Scenario],
) -> HistoryReport:
    usable = [h for h in horizons if h < len(closes)]
    return HistoryReport(
        bars=len(closes),
        first_price=closes[0],
        last_price=closes[-1],
        windows=[window_stats(closes, h, round_trip_cost) for h in usable],
        oracles=[(sc, oracle_upper_bound(closes, sc.leg_cost, sc.delay_bars)) for sc in scenarios],
    )
