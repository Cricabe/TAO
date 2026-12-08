"""Scalping feasibility math. Pure functions: no network, no clock, no randomness.

Conventions
-----------
* A *round trip* is base -> quote -> base (e.g. TAO -> USDT -> TAO).
* ``loss`` / ``cost`` are fractions of capital (0.024 == 2.4 %).
* All growth is compounded multiplicatively; nothing here is a forecast.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class RoundTrip:
    """One measured base -> quote -> base round trip at executable quotes."""

    base: str
    quote: str
    amount_in: float
    quote_out: float
    amount_back: float

    @property
    def loss(self) -> float:
        """Fraction of the starting amount lost to spread + fees."""
        return 1.0 - self.amount_back / self.amount_in

    @property
    def leg_cost(self) -> float:
        """Equivalent cost of a single leg, assuming both legs cost the same."""
        return leg_cost_from_round_trip(self.loss)


def _check_fraction(name: str, value: float, *, lo: float = 0.0, hi: float = 1.0) -> None:
    if not (lo <= value < hi) or math.isnan(value):
        raise ValueError(f"{name} must be in [{lo}, {hi}), got {value!r}")


def leg_cost_from_round_trip(loss: float) -> float:
    """Per-leg cost k such that (1-k)^2 == 1-loss."""
    _check_fraction("loss", loss)
    return 1.0 - math.sqrt(1.0 - loss)


def round_trip_from_leg_cost(leg_cost: float) -> float:
    """Round-trip loss produced by paying ``leg_cost`` twice."""
    _check_fraction("leg_cost", leg_cost)
    return 1.0 - (1.0 - leg_cost) ** 2


def breakeven_drop_sell_first(loss: float) -> float:
    """You hold the base asset, sell it, and plan to buy it back cheaper.

    Returns the fraction the price has to *fall* (between the two fills) for
    the round trip to return exactly the starting amount.
    """
    _check_fraction("loss", loss)
    return loss


def breakeven_rise_buy_first(loss: float) -> float:
    """You hold the quote asset, buy the base, and plan to sell it higher.

    Returns the fraction the price has to *rise* for the round trip to return
    exactly the starting quote amount.
    """
    _check_fraction("loss", loss)
    return loss / (1.0 - loss)


def breakeven_win_rate(cost: float, gain: float, stop: float) -> float:
    """Win rate at which expected log growth per trade is exactly zero.

    A trade wins ``gain`` (gross) with probability p, otherwise loses ``stop``
    (gross); ``cost`` is the round-trip loss paid on every trade.  Returns a
    value > 1 when no win rate can make the trade profitable.
    """
    _check_fraction("cost", cost)
    _check_fraction("stop", stop)
    if gain <= 0:
        raise ValueError("gain must be positive")
    win = math.log((1.0 + gain) * (1.0 - cost))
    lose = math.log((1.0 - stop) * (1.0 - cost))
    if win <= lose:
        return math.inf
    # p*win + (1-p)*lose == 0
    return -lose / (win - lose)


def expected_growth_per_trade(win_rate: float, gain: float, stop: float, cost: float) -> float:
    """Geometric-mean growth factor minus one, per round trip."""
    if not 0.0 <= win_rate <= 1.0:
        raise ValueError("win_rate must be within [0, 1]")
    _check_fraction("cost", cost)
    _check_fraction("stop", stop)
    if gain <= 0:
        raise ValueError("gain must be positive")
    win = math.log((1.0 + gain) * (1.0 - cost))
    lose = math.log((1.0 - stop) * (1.0 - cost))
    return math.exp(win_rate * win + (1.0 - win_rate) * lose) - 1.0


def compound(start: float, growth_per_trade: float, trades: int) -> float:
    """Capital after ``trades`` round trips growing by ``growth_per_trade`` each."""
    if start < 0:
        raise ValueError("start must be non-negative")
    if trades < 0:
        raise ValueError("trades must be non-negative")
    if growth_per_trade <= -1.0:
        raise ValueError("growth_per_trade must be greater than -1")
    return start * (1.0 + growth_per_trade) ** trades


def trades_to_target(start: float, target: float, growth_per_trade: float) -> float:
    """Round trips needed to grow ``start`` into ``target``.

    Returns 0 when already there and ``math.inf`` when the edge is not
    positive (the target is unreachable: capital only shrinks or stays flat).
    """
    if start <= 0 or target <= 0:
        raise ValueError("start and target must be positive")
    if start >= target:
        return 0.0
    if growth_per_trade <= 0:
        return math.inf
    return math.log(target / start) / math.log(1.0 + growth_per_trade)


def trades_until_fraction_left(growth_per_trade: float, fraction: float = 0.5) -> float:
    """Round trips until only ``fraction`` of capital remains, for a negative edge."""
    if not 0.0 < fraction < 1.0:
        raise ValueError("fraction must be within (0, 1)")
    if growth_per_trade >= 0:
        return math.inf
    if growth_per_trade <= -1.0:
        return 1.0
    return math.log(fraction) / math.log(1.0 + growth_per_trade)


# --------------------------------------------------------------------------
# Historical analysis: strategy-independent bounds
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class WindowStats:
    """How large price moves are over a fixed horizon, compared with a cost."""

    horizon: int  # in bars
    windows: int
    median_abs_move: float
    p90_abs_move: float
    p99_abs_move: float
    share_above_cost: float  # share of windows whose |move| exceeds the cost


def _quantile(sorted_values: Sequence[float], q: float) -> float:
    if not sorted_values:
        raise ValueError("no values")
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_values[lo]
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def window_stats(prices: Sequence[float], horizon: int, cost: float) -> WindowStats:
    """Distribution of |price[t+horizon]/price[t] - 1| over every start bar t."""
    if horizon < 1:
        raise ValueError("horizon must be >= 1")
    _check_fraction("cost", cost)
    n = len(prices) - horizon
    if n < 1:
        raise ValueError("not enough prices for this horizon")
    moves = sorted(abs(prices[i + horizon] / prices[i] - 1.0) for i in range(n))
    above = sum(1 for m in moves if m > cost)
    return WindowStats(
        horizon=horizon,
        windows=n,
        median_abs_move=_quantile(moves, 0.5),
        p90_abs_move=_quantile(moves, 0.9),
        p99_abs_move=_quantile(moves, 0.99),
        share_above_cost=above / n,
    )


@dataclass(frozen=True)
class OracleResult:
    """Best possible outcome for a trader with perfect foresight."""

    final_base: float  # base units at the end, starting from 1.0
    switches: int  # number of legs (two legs == one round trip)

    @property
    def round_trips(self) -> float:
        return self.switches / 2.0

    @property
    def growth(self) -> float:
        return self.final_base - 1.0


def oracle_upper_bound(prices: Sequence[float], leg_cost: float, delay: int = 0) -> OracleResult:
    """Upper bound on what *any* strategy could have made on this price path.

    The oracle starts with 1.0 unit of the base asset, knows every future
    price, and must end in the base asset.  Each leg costs ``leg_cost`` and is
    decided at bar t but filled at the price of bar t+delay (a floating-rate
    swap settles later than it is requested).  A real strategy without
    foresight earns a small fraction of this, so if the oracle barely grows,
    nobody can.
    """
    _check_fraction("leg_cost", leg_cost)
    if delay < 0:
        raise ValueError("delay must be >= 0")
    n = len(prices)
    if n == 0:
        raise ValueError("no prices")
    if any(p <= 0 for p in prices):
        raise ValueError("prices must be positive")

    neg = -math.inf
    # Log-wealth in each state, plus the number of legs used to get there.
    base = [neg] * n  # log(units of base) when holding base at bar t
    quote = [neg] * n  # log(units of quote) when holding quote at bar t
    base_sw = [0] * n
    quote_sw = [0] * n
    base[0] = 0.0
    keep = math.log(1.0 - leg_cost)
    logp = [math.log(p) for p in prices]

    def better(value: float, switches: int, cur_value: float, cur_switches: int) -> bool:
        if value > cur_value + 1e-15:
            return True
        return abs(value - cur_value) <= 1e-15 and switches < cur_switches

    for t in range(n):
        if base[t] > neg:
            if t + 1 < n and better(base[t], base_sw[t], base[t + 1], base_sw[t + 1]):
                base[t + 1], base_sw[t + 1] = base[t], base_sw[t]
            u = t + delay
            if delay == 0:
                # Same-bar fill: quote state at t itself.
                v = base[t] + logp[t] + keep
                if better(v, base_sw[t] + 1, quote[t], quote_sw[t]):
                    quote[t], quote_sw[t] = v, base_sw[t] + 1
            elif u < n:
                v = base[t] + logp[u] + keep
                if better(v, base_sw[t] + 1, quote[u], quote_sw[u]):
                    quote[u], quote_sw[u] = v, base_sw[t] + 1
        if quote[t] > neg:
            if t + 1 < n and better(quote[t], quote_sw[t], quote[t + 1], quote_sw[t + 1]):
                quote[t + 1], quote_sw[t + 1] = quote[t], quote_sw[t]
            u = t + delay
            if delay == 0:
                # Buying back in the same bar it was sold can never help, and
                # allowing it would need a second pass; skip to the next bar.
                if t + 1 < n:
                    v = quote[t] - logp[t + 1] + keep
                    if better(v, quote_sw[t] + 1, base[t + 1], base_sw[t + 1]):
                        base[t + 1], base_sw[t + 1] = v, quote_sw[t] + 1
            elif u < n:
                v = quote[t] - logp[u] + keep
                if better(v, quote_sw[t] + 1, base[u], base_sw[u]):
                    base[u], base_sw[u] = v, quote_sw[t] + 1

    return OracleResult(final_base=math.exp(base[n - 1]), switches=base_sw[n - 1])
