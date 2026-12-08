import itertools
import math

import pytest

from taowallet import scalping as s


def test_round_trip_loss_and_leg_cost():
    rt = s.RoundTrip("tao", "usdtbsc", amount_in=10.0, quote_out=1529.7, amount_back=9.76)
    assert rt.loss == pytest.approx(0.024)
    assert (1 - rt.leg_cost) ** 2 == pytest.approx(1 - rt.loss)


def test_leg_and_round_trip_are_inverse():
    for loss in (0.0, 0.002, 0.024, 0.13, 0.9):
        assert s.round_trip_from_leg_cost(s.leg_cost_from_round_trip(loss)) == pytest.approx(loss)


@pytest.mark.parametrize("bad", [-0.01, 1.0, 1.5, math.nan])
def test_fractions_are_validated(bad):
    with pytest.raises(ValueError):
        s.leg_cost_from_round_trip(bad)


def test_breakeven_moves():
    # Sell first: price must drop by exactly the round-trip loss.
    loss = 0.024
    drop = s.breakeven_drop_sell_first(loss)
    start = 10.0
    price = 150.0
    k = s.leg_cost_from_round_trip(loss)
    quote = start * price * (1 - k)
    back = quote / (price * (1 - drop)) * (1 - k)
    assert back == pytest.approx(start)
    # Buy first: price must rise by loss / (1 - loss).
    rise = s.breakeven_rise_buy_first(loss)
    usd = 1000.0
    base = usd / price * (1 - k)
    out = base * price * (1 + rise) * (1 - k)
    assert out == pytest.approx(usd)
    assert rise > drop


def test_breakeven_win_rate_zero_cost_symmetric_is_about_half():
    p = s.breakeven_win_rate(cost=0.0, gain=0.01, stop=0.01)
    assert 0.5 < p < 0.51  # slightly above 0.5 because losses compound harder


def test_breakeven_win_rate_is_consistent_with_expected_growth():
    cost, gain, stop = 0.002, 0.01, 0.008
    p = s.breakeven_win_rate(cost, gain, stop)
    assert 0 < p < 1
    assert s.expected_growth_per_trade(p, gain, stop, cost) == pytest.approx(0.0, abs=1e-12)
    assert s.expected_growth_per_trade(min(1.0, p + 0.05), gain, stop, cost) > 0
    assert s.expected_growth_per_trade(p - 0.05, gain, stop, cost) < 0


def test_breakeven_win_rate_impossible_when_cost_exceeds_gain():
    # A 0.5 % target cannot pay for a 2.4 % round trip even winning every time.
    p = s.breakeven_win_rate(cost=0.024, gain=0.005, stop=0.005)
    assert p > 1
    assert s.expected_growth_per_trade(1.0, 0.005, 0.005, 0.024) < 0


def test_compound_and_trades_to_target():
    assert s.compound(10.0, 0.01, 0) == 10.0
    assert s.compound(10.0, -0.024, 50) == pytest.approx(10.0 * 0.976**50)
    n = s.trades_to_target(10.0, 100.0, 0.01)
    assert s.compound(10.0, 0.01, math.ceil(n)) >= 100.0
    assert s.compound(10.0, 0.01, math.floor(n) - 1) < 100.0
    assert s.trades_to_target(100.0, 100.0, -0.5) == 0.0
    assert s.trades_to_target(10.0, 100.0, 0.0) == math.inf
    assert s.trades_to_target(10.0, 100.0, -0.02) == math.inf
    with pytest.raises(ValueError):
        s.trades_to_target(0.0, 100.0, 0.01)
    with pytest.raises(ValueError):
        s.compound(10.0, -1.0, 1)


def test_trades_until_fraction_left():
    n = s.trades_until_fraction_left(-0.024, 0.5)
    assert 0.976**n == pytest.approx(0.5)
    assert s.trades_until_fraction_left(0.01) == math.inf
    with pytest.raises(ValueError):
        s.trades_until_fraction_left(-0.02, 1.0)


def test_window_stats():
    prices = [100.0, 101.0, 100.0, 103.0, 100.0]
    st = s.window_stats(prices, horizon=1, cost=0.02)
    assert st.windows == 4
    # moves: 1 %, 0.990..%, 3 %, 2.91 % -> two above 2 %
    assert st.share_above_cost == pytest.approx(0.5)
    assert st.p99_abs_move <= 0.03 + 1e-12
    st2 = s.window_stats(prices, horizon=4, cost=0.02)
    assert st2.windows == 1 and st2.share_above_cost == 0.0 and st2.median_abs_move == 0.0
    with pytest.raises(ValueError):
        s.window_stats(prices, horizon=5, cost=0.02)
    with pytest.raises(ValueError):
        s.window_stats(prices, horizon=0, cost=0.02)


def _brute_force(prices, leg_cost, delay):
    """Enumerate every set of decision bars; legs alternate sell, buy, ..."""
    n = len(prices)
    best = (1.0, 0)
    for k in range(0, n + 1, 2):  # must end in base: even number of legs
        for bars in itertools.combinations(range(n), k):
            fills = [b + delay for b in bars]
            if any(f >= n for f in fills):
                continue
            # A leg can only be decided once the previous one has filled, and
            # a buy cannot fill in the same bar as the sell that funds it.
            ok = True
            for i in range(1, k):
                gap = 1 if delay == 0 and i % 2 == 1 else 0
                if bars[i] < fills[i - 1] + gap:
                    ok = False
                    break
            if not ok:
                continue
            base, quote, holding = 1.0, 0.0, "base"
            for f in fills:
                if holding == "base":
                    quote, holding = base * prices[f] * (1 - leg_cost), "quote"
                else:
                    base, holding = quote / prices[f] * (1 - leg_cost), "base"
            if base > best[0] + 1e-12 or (abs(base - best[0]) <= 1e-12 and k < best[1]):
                best = (base, k)
    return best


@pytest.mark.parametrize("delay", [0, 1, 2])
@pytest.mark.parametrize("leg_cost", [0.0, 0.001, 0.012, 0.05])
def test_oracle_matches_brute_force(delay, leg_cost):
    series = [
        [100, 104, 98, 107, 95, 99, 110, 101],
        [100, 99, 98, 97, 96, 95, 94, 93],
        [100, 101, 102, 103, 104, 105, 106, 107],
        [100, 130, 70, 140, 60, 150, 50, 160],
        [100, 100, 100, 100],
        [100],
    ]
    for prices in series:
        prices = [float(p) for p in prices]
        got = s.oracle_upper_bound(prices, leg_cost, delay)
        want_base, want_legs = _brute_force(prices, leg_cost, delay)
        assert got.final_base == pytest.approx(want_base), (prices, leg_cost, delay)
        assert got.switches == want_legs, (prices, leg_cost, delay)


def test_oracle_never_below_holding_and_monotone_in_cost():
    prices = [100.0, 104.0, 98.0, 107.0, 95.0, 99.0, 110.0, 101.0, 97.0, 103.0]
    previous = math.inf
    for leg_cost in (0.0, 0.001, 0.005, 0.012, 0.03, 0.2):
        result = s.oracle_upper_bound(prices, leg_cost, delay=1)
        assert result.final_base >= 1.0 - 1e-12
        assert result.final_base <= previous + 1e-12
        previous = result.final_base
    assert s.oracle_upper_bound(prices, 0.2, 1).switches == 0


def test_oracle_rejects_bad_input():
    with pytest.raises(ValueError):
        s.oracle_upper_bound([], 0.01)
    with pytest.raises(ValueError):
        s.oracle_upper_bound([1.0, 0.0], 0.01)
    with pytest.raises(ValueError):
        s.oracle_upper_bound([1.0, 2.0], 0.01, delay=-1)
