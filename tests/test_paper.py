from decimal import Decimal

import pytest

from taowallet.paper import PaperConfig, PaperTrader


class FakeMarket:
    """A venue with a mid price path and a fixed cost per leg."""

    def __init__(self, prices, leg_cost="0.012"):
        self.prices = [Decimal(str(p)) for p in prices]
        self.keep = Decimal("1") - Decimal(leg_cost)
        self.i = -1

    def quote(self, amount, src, dst):
        self.i = min(self.i + 1, len(self.prices) - 1)
        price = self.prices[self.i]
        if src == "tao":
            return amount * price * self.keep
        return amount / price * self.keep


def run(prices, leg_cost="0.012", **cfg):
    market = FakeMarket(prices, leg_cost)
    defaults = dict(size=Decimal("1"), entry=0.01, take=0.005, stop=0.03, ema_span=3, warmup=2, fill_delay=0)
    defaults.update(cfg)
    trader = PaperTrader(PaperConfig(**defaults), market.quote)
    for _ in prices:
        trader.step()
    return trader


def test_flat_market_never_trades():
    trader = run([100] * 30)
    assert trader.trades == [] and trader.events == []
    assert trader.mark_to_market() == Decimal("1")


def test_pop_then_big_drop_takes_profit_net_of_costs():
    # +3 % pop triggers the sell; a 6 % drop more than pays the 2.4 % round trip.
    prices = [100, 100, 100, 100, 103, 97, 97, 97]
    trader = run(prices)
    kinds = [(e.kind, e.reason) for e in trader.events]
    assert kinds == [("sell", "signal"), ("buy", "take")]
    trade = trader.trades[0]
    expected = Decimal("1") * Decimal("103") * Decimal("0.988") / Decimal("97") * Decimal("0.988")
    assert trade.base_after == expected
    assert trade.won and trader.base_amount == expected


def test_small_dip_is_not_enough_to_cover_costs():
    # Price falls 1 % after the sell: a win on paper, a loss after 2.4 % costs.
    prices = [100, 100, 100, 100, 103, 102, 102, 102, 102]
    trader = run(prices, max_hold=3)
    assert [(e.kind, e.reason) for e in trader.events] == [("sell", "signal"), ("buy", "timeout")]
    assert not trader.trades[0].won
    assert trader.base_amount < Decimal("1")


def test_stop_when_price_runs_away():
    prices = [100, 100, 100, 100, 103, 108, 108]
    trader = run(prices)
    assert [(e.kind, e.reason) for e in trader.events] == [("sell", "signal"), ("buy", "stop")]
    assert trader.trades[0].base_after < Decimal("0.97")


def test_fill_delay_uses_the_later_quote():
    # Signal at the 103 bar, but the fill happens one poll later at 101.
    prices = [100, 100, 100, 100, 103, 101, 101, 101]
    trader = run(prices, fill_delay=1)
    sell = trader.events[0]
    assert sell.kind == "sell" and sell.poll == 6
    assert sell.quote_amount == Decimal("1") * Decimal("101") * Decimal("0.988")


def test_mark_to_market_while_holding_quote():
    prices = [100, 100, 100, 100, 103, 103, 103]
    trader = run(prices)
    assert trader.state == "quote"
    mtm = trader.mark_to_market()
    assert mtm == Decimal("1") * Decimal("103") * Decimal("0.988") / Decimal("103") * Decimal("0.988")
    assert trader.summary()["realized"] is None


def test_warmup_applies_again_after_a_round_trip():
    prices = [100, 100, 100, 100, 103, 97] + [97, 100, 97] + [97] * 5
    trader = run(prices, warmup=3)
    # After the buy the average restarts: the 100 spike right after it must not
    # fire a new sell because fewer than `warmup` quotes have been seen.
    assert len([e for e in trader.events if e.kind == "sell"]) == 1


def test_summary_counts():
    trader = run([100, 100, 100, 100, 103, 97, 97, 97])
    s = trader.summary()
    assert s["round_trips"] == 1 and s["wins"] == 1 and s["losses"] == 0
    assert s["state"] == "base" and s["realized"] == trader.base_amount


@pytest.mark.parametrize(
    "bad",
    [dict(size=Decimal("0")), dict(take=0), dict(stop=1.0), dict(ema_span=0), dict(fill_delay=-1), dict(max_hold=0)],
)
def test_config_validation(bad):
    with pytest.raises(ValueError):
        PaperConfig(**bad)
