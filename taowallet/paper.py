"""Paper trading against live, executable quotes.  No funds ever move.

The strategy is deliberately simple (sell the base asset after a pop, buy it
back cheaper).  Because every fill uses the amount the swap service says it
would actually pay - spread and fees included - the simulated result already
contains the real cost of trading there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable

# (amount, src, dst) -> amount of dst received
QuoteFn = Callable[[Decimal, str, str], Decimal]


@dataclass(frozen=True)
class PaperConfig:
    base: str = "tao"
    quote: str = "usdtbsc"
    size: Decimal = Decimal("1")
    entry: float = 0.01  # sell when the sell rate is this far above its average
    take: float = 0.005  # buy back once it returns this much more base than sold
    stop: float = 0.03  # give up once buying back would lose this much
    ema_span: int = 20  # polls in the rate average
    warmup: int = 5  # polls before the first signal is allowed
    fill_delay: int = 1  # polls between a decision and its fill (floating rate)
    max_hold: "int | None" = None  # polls to wait in the quote asset before giving up

    def __post_init__(self) -> None:
        if self.size <= 0:
            raise ValueError("size must be positive")
        if self.entry < 0 or self.take <= 0 or not 0 < self.stop < 1:
            raise ValueError("entry >= 0, take > 0 and 0 < stop < 1 are required")
        if self.ema_span < 1 or self.warmup < 0 or self.fill_delay < 0:
            raise ValueError("ema_span >= 1, warmup >= 0 and fill_delay >= 0 are required")
        if self.max_hold is not None and self.max_hold < 1:
            raise ValueError("max_hold must be >= 1")


@dataclass(frozen=True)
class Event:
    poll: int
    kind: str  # "sell", "buy"
    reason: str  # "signal", "take", "stop", "timeout"
    base_amount: Decimal
    quote_amount: Decimal


@dataclass(frozen=True)
class ClosedTrade:
    base_before: Decimal
    base_after: Decimal
    reason: str

    @property
    def pnl(self) -> Decimal:
        return self.base_after - self.base_before

    @property
    def won(self) -> bool:
        return self.base_after > self.base_before


@dataclass
class PaperTrader:
    config: PaperConfig
    quote_fn: QuoteFn
    polls: int = 0
    state: str = "base"  # "base" or "quote"
    base_amount: Decimal = field(init=False)
    quote_amount: Decimal = Decimal("0")
    ema: "float | None" = None
    samples: int = 0  # quotes seen since the average was last reset
    pending: "tuple[str, int] | None" = None  # (reason, polls left until the fill)
    entry_base: Decimal = Decimal("0")
    held_polls: int = 0
    events: "list[Event]" = field(default_factory=list)
    trades: "list[ClosedTrade]" = field(default_factory=list)
    last_rate: "float | None" = None

    def __post_init__(self) -> None:
        self.base_amount = self.config.size

    # -- one poll ----------------------------------------------------------

    def step(self) -> "list[Event]":
        """Fetch one quote and act on it.  Returns the fills of this poll."""
        self.polls += 1
        before = len(self.events)
        if self.state == "base":
            self._step_base()
        else:
            self._step_quote()
        return self.events[before:]

    def _step_base(self) -> None:
        cfg = self.config
        out = self.quote_fn(self.base_amount, cfg.base, cfg.quote)
        rate = float(out / self.base_amount)
        self.last_rate = rate
        average_before = self.ema
        alpha = 2.0 / (cfg.ema_span + 1.0)
        self.ema = rate if self.ema is None else self.ema + alpha * (rate - self.ema)
        self.samples += 1

        if self.pending is not None:
            reason, left = self.pending
            if left > 0:
                self.pending = (reason, left - 1)
                return
            self._fill_sell(out, reason)
            return
        if average_before is None or self.samples <= cfg.warmup:
            return
        if rate >= average_before * (1.0 + cfg.entry):
            if cfg.fill_delay == 0:
                self._fill_sell(out, "signal")
            else:
                self.pending = ("signal", cfg.fill_delay - 1)

    def _fill_sell(self, quote_out: Decimal, reason: str) -> None:
        self.entry_base = self.base_amount
        self.events.append(Event(self.polls, "sell", reason, self.base_amount, quote_out))
        self.quote_amount = quote_out
        self.base_amount = Decimal("0")
        self.state = "quote"
        self.pending = None
        self.held_polls = 0

    def _step_quote(self) -> None:
        cfg = self.config
        back = self.quote_fn(self.quote_amount, cfg.quote, cfg.base)
        self.held_polls += 1

        if self.pending is not None:
            reason, left = self.pending
            if left > 0:
                self.pending = (reason, left - 1)
                return
            self._fill_buy(back, reason)
            return
        reason = None
        if back >= self.entry_base * Decimal(str(1.0 + cfg.take)):
            reason = "take"
        elif back <= self.entry_base * Decimal(str(1.0 - cfg.stop)):
            reason = "stop"
        elif cfg.max_hold is not None and self.held_polls >= cfg.max_hold:
            reason = "timeout"
        if reason is None:
            return
        if cfg.fill_delay == 0:
            self._fill_buy(back, reason)
        else:
            self.pending = (reason, cfg.fill_delay - 1)

    def _fill_buy(self, base_back: Decimal, reason: str) -> None:
        self.events.append(Event(self.polls, "buy", reason, base_back, self.quote_amount))
        self.trades.append(ClosedTrade(self.entry_base, base_back, reason))
        self.base_amount = base_back
        self.quote_amount = Decimal("0")
        self.state = "base"
        self.pending = None
        self.ema = None  # the size changed; restart the average
        self.samples = 0

    # -- results -----------------------------------------------------------

    def mark_to_market(self) -> Decimal:
        """Base units you would hold if you closed everything right now."""
        if self.state == "base":
            return self.base_amount
        return self.quote_fn(self.quote_amount, self.config.quote, self.config.base)

    def summary(self) -> dict:
        wins = sum(1 for t in self.trades if t.won)
        return {
            "polls": self.polls,
            "round_trips": len(self.trades),
            "wins": wins,
            "losses": len(self.trades) - wins,
            "start": self.config.size,
            "state": self.state,
            "realized": self.base_amount if self.state == "base" else None,
        }
