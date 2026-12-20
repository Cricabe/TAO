import json
from decimal import Decimal

import pytest

from taowallet import cli
from taowallet.changenow import ChangeNow
from taowallet.market import Candle


class Capture:
    def __init__(self):
        self.lines = []
        self.errors = []

    def out(self, *parts, **_):
        self.lines.append(" ".join(str(p) for p in parts))

    def err(self, *parts, **_):
        self.errors.append(" ".join(str(p) for p in parts))

    @property
    def text(self):
        return "\n".join(self.lines)


class FakeQuotes:
    """ChangeNOW stand-in: fixed price, fixed cost per leg."""

    def __init__(self, price=150.0, leg_cost=0.012, fail=()):
        self.price, self.keep, self.fail = price, 1 - leg_cost, set(fail)
        self.calls = 0

    def __call__(self, method, url, headers, body):
        self.calls += 1
        if "/v1/currencies" in url:
            return 200, json.dumps(
                [
                    {"ticker": "tao", "name": "Bittensor", "supportsFixedRate": True, "hasExternalId": False},
                    {"ticker": "xrp", "name": "Ripple", "supportsFixedRate": True, "hasExternalId": True},
                ]
            )
        if "/v1/min-amount/" in url:
            return 200, json.dumps({"minAmount": 0.0015})
        if "/v1/exchange-amount/" in url:
            tail = url.split("/v1/exchange-amount/")[1].split("?")[0]
            amount, pair = tail.split("/")
            src, dst = pair.split("_")
            if src in self.fail or dst in self.fail:
                return 400, json.dumps({"error": "pair_is_inactive", "message": "Pair is inactive"})
            amount = float(amount)
            out = amount * self.price * self.keep if src == "tao" else amount / self.price * self.keep
            return 200, json.dumps({"estimatedAmount": out, "transactionSpeedForecast": "1-15"})
        raise AssertionError(url)


def make_ctx(quotes=None, **extra):
    cap = Capture()
    quotes = quotes or FakeQuotes()
    ctx = cli.Context(
        out=cap.out,
        err=cap.err,
        sleep=lambda s: None,
        client_factory=lambda: ChangeNow(api_key="", transport=quotes, sleep=lambda s: None),
        **extra,
    )
    return ctx, cap


def test_no_command_prints_help(capsys):
    assert cli.main([]) == 2
    assert "tao-wallet" in capsys.readouterr().out


def test_monedas_filters():
    ctx, cap = make_ctx()
    assert cli.main(["monedas", "--buscar", "rip"], ctx) == 0
    assert "xrp" in cap.text and "requiere memo" in cap.text and "tao " not in cap.text
    assert "1 monedas" in cap.text


def test_cotizar():
    ctx, cap = make_ctx()
    assert cli.main(["cotizar", "2", "tao", "usdtbsc"], ctx) == 0
    assert "2 TAO -> 296.4 USDTBSC" in cap.text
    assert "Mínimo aceptado: 0.0015 TAO" in cap.text


def test_cotizar_rejects_bad_amount(capsys):
    ctx, _ = make_ctx()
    with pytest.raises(SystemExit):
        cli.main(["cotizar", "-1", "tao", "usdtbsc"], ctx)
    with pytest.raises(SystemExit):
        cli.main(["cotizar", "nan", "tao", "usdtbsc"], ctx)


def test_costo_reports_loss_and_meaning():
    ctx, cap = make_ctx()
    assert cli.main(["costo", "--monto", "2", "--contra", "usdtbsc"], ctx) == 0
    # (1 - 0.012)^2 = 0.976144 -> 2.39 % loss
    assert "2.39 %" in cap.text
    assert "pierdes aunque aciertes el 100 %" in cap.text
    assert "Mejor caso" in cap.text


def test_costo_shows_failed_pairs_but_still_answers():
    ctx, cap = make_ctx(FakeQuotes(fail={"btc"}))
    assert cli.main(["costo", "--monto", "2", "--contra", "btc", "--contra", "usdtbsc"], ctx) == 0
    assert "Pair is inactive" in cap.text and "Mejor caso" in cap.text


def test_costo_fails_cleanly_when_nothing_quotes():
    ctx, cap = make_ctx(FakeQuotes(fail={"btc"}))
    assert cli.main(["costo", "--contra", "btc"], ctx) == 1
    assert any("Error:" in e for e in cap.errors)


def test_meta_unreachable_at_changenow_cost():
    ctx, cap = make_ctx()
    assert cli.main(["meta", "--capital", "5", "--costo", "2.4", "--acierto", "55"], ctx) == 0
    assert "x20.0" in cap.text and "nunca" in cap.text and "<- tu supuesto" in cap.text


def test_meta_measures_cost_when_missing_and_handles_reached_goal():
    ctx, cap = make_ctx()
    assert cli.main(["meta", "--capital", "150"], ctx) == 0
    assert "medido ahora" in cap.text and "Ya tienes el objetivo." in cap.text


def test_meta_reachable_with_low_cost_and_high_win_rate():
    ctx, cap = make_ctx()
    assert cli.main(["meta", "--capital", "10", "--costo", "0.2", "--ganancia", "3", "--stop", "2"], ctx) == 0
    row = next(line for line in cap.lines if line.strip().startswith("80 %"))
    assert "nunca" not in row


def test_historia():
    closes = [100.0 + (i % 7) * 0.8 - (i % 3) for i in range(600)]

    def candles(symbol, minutes, *, end_ms):
        assert symbol == "TAOUSDT" and minutes == 1440 and end_ms == 123
        return [Candle(i * 60_000, c) for i, c in enumerate(closes)]

    ctx, cap = make_ctx(candles=candles, now_ms=lambda: 123)
    assert cli.main(["historia", "--dias", "1", "--costo", "2.4"], ctx) == 0
    assert "600 velas" in cap.text and "Techo teórico" in cap.text and "15 min" in cap.text
    assert "24 h" not in cap.text  # horizon longer than the data is skipped


def test_historia_needs_enough_data():
    ctx, cap = make_ctx(candles=lambda *a, **k: [Candle(0, 1.0)], now_ms=lambda: 1)
    assert cli.main(["historia", "--costo", "2.4"], ctx) == 1


def test_simular_runs_for_the_duration_and_reports():
    clock = {"t": 0.0}

    def sleep(seconds):
        clock["t"] += seconds

    ctx, cap = make_ctx(monotonic=lambda: clock["t"])
    ctx.sleep = sleep
    assert cli.main(["simular", "--duracion", "100", "--intervalo", "10", "--verboso"], ctx) == 0
    assert "SIMULACIÓN EN PAPEL" in cap.text
    assert "Consultas: 11." in cap.text  # one at t=0, then every 10 s through t=100
    assert "terminarías con 1 TAO" in cap.text


def test_simular_stops_after_repeated_quote_failures():
    ctx, cap = make_ctx(FakeQuotes(fail={"usdtbsc"}), monotonic=lambda: 0.0)
    assert cli.main(["simular", "--duracion", "1000", "--intervalo", "1"], ctx) == 1
    assert len(cap.errors) >= 5


def test_percent_parser():
    assert cli._percent("2.4") == pytest.approx(0.024)
    assert cli._percent("2,4%") == pytest.approx(0.024)
    with pytest.raises(Exception):
        cli._percent("100")
    with pytest.raises(Exception):
        cli._percent("-1")
    assert cli.num(Decimal("1.500000")) == "1.5"
    assert cli.count(float("inf")) == "nunca"
