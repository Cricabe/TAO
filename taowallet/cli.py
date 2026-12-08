"""Command line interface: ``tao-wallet <comando>`` (or ``python -m taowallet``)."""

from __future__ import annotations

import argparse
import getpass
import math
import os
import sys
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Sequence

from . import __version__
from .analysis import Scenario, best_row, history_report, measure_many
from .changenow import FINAL_STATUSES, ChangeNow, ChangeNowError, describe_status
from .http import HttpError
from .market import fetch_minute_closes
from .paper import PaperConfig, PaperTrader
from .scalping import (
    breakeven_rise_buy_first,
    breakeven_win_rate,
    compound,
    expected_growth_per_trade,
    leg_cost_from_round_trip,
    trades_to_target,
    trades_until_fraction_left,
)

DEFAULT_QUOTES = ("usdtbsc", "usdtsol", "usdc", "btc")
DEFAULT_AMOUNTS = ("0.5", "2", "10")


class UserError(Exception):
    """A problem the user can fix; shown without a traceback."""


@dataclass
class Context:
    """Everything the commands touch outside the process, so tests can fake it."""

    out: Callable[..., None] = print
    err: Callable[..., None] = lambda *a, **k: print(*a, file=sys.stderr, **k)
    input: Callable[[str], str] = input
    getpass: Callable[[str], str] = getpass.getpass
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    now_ms: Callable[[], int] = lambda: int(time.time() * 1000)
    is_tty: Callable[[], bool] = lambda: sys.stdin.isatty() and sys.stdout.isatty()
    env: "dict[str, str]" = field(default_factory=lambda: dict(os.environ))
    client_factory: Callable[[], ChangeNow] = ChangeNow
    candles: Callable[..., Any] = fetch_minute_closes
    wallet: Any = None  # taowallet.wallet module (imported lazily)
    chain: Any = None  # taowallet.chain module (imported lazily)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _decimal(text: str) -> Decimal:
    try:
        value = Decimal(str(text).replace(",", "."))
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"número inválido: {text!r}") from None
    if not value.is_finite():
        raise argparse.ArgumentTypeError(f"número inválido: {text!r}")
    return value


def _positive_decimal(text: str) -> Decimal:
    value = _decimal(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("debe ser mayor que cero")
    return value


def _percent(text: str) -> float:
    """Parse '2.4' or '2.4%' as the fraction 0.024."""
    value = _decimal(str(text).rstrip("%"))
    if value < 0 or value >= 100:
        raise argparse.ArgumentTypeError("porcentaje fuera de rango (0 a 100)")
    return float(value) / 100.0


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"entero inválido: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError("debe ser al menos 1")
    return value


def pct(fraction: float, digits: int = 2) -> str:
    return f"{fraction * 100:.{digits}f} %"


def num(value: "Decimal | float", digits: int = 6) -> str:
    text = f"{Decimal(str(value)):.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def count(value: float) -> str:
    if math.isinf(value):
        return "nunca"
    return f"{math.ceil(value):,}".replace(",", ".")


# --------------------------------------------------------------------------
# quotes and cost analysis (no wallet, no key, nothing moves)
# --------------------------------------------------------------------------


def cmd_monedas(args: argparse.Namespace, ctx: Context) -> int:
    needle = (args.buscar or "").lower()
    rows = ctx.client_factory().currencies()
    shown = 0
    for row in sorted(rows, key=lambda r: str(r.get("ticker", ""))):
        ticker, name = str(row.get("ticker", "")), str(row.get("name", ""))
        if needle and needle not in ticker.lower() and needle not in name.lower():
            continue
        fixed = "tasa fija" if row.get("supportsFixedRate") else ""
        memo = "requiere memo" if row.get("hasExternalId") else ""
        ctx.out(f"{ticker:14} {name:32} {fixed:10} {memo}".rstrip())
        shown += 1
    ctx.out(f"\n{shown} monedas" + (f" que coinciden con '{needle}'" if needle else ""))
    return 0


def cmd_cotizar(args: argparse.Namespace, ctx: Context) -> int:
    client = ctx.client_factory()
    est = client.estimate(args.monto, args.de, args.a)
    ctx.out(f"{num(est.amount_in)} {est.src.upper()} -> {num(est.amount_out)} {est.dst.upper()}")
    ctx.out(f"Tasa efectiva: 1 {est.src.upper()} = {num(est.rate, 8)} {est.dst.upper()} (comisiones incluidas)")
    if est.speed_minutes:
        ctx.out(f"Demora estimada: {est.speed_minutes} min")
    if est.warning:
        ctx.out(f"Aviso de ChangeNOW: {est.warning}")
    try:
        minimum = client.min_amount(args.de, args.a)
        ctx.out(f"Mínimo aceptado: {num(minimum, 8)} {est.src.upper()}")
    except ChangeNowError:
        pass
    ctx.out("Es una tasa flotante: lo que recibes se fija cuando llega tu depósito, no ahora.")
    return 0


def _explain_cost(loss: float, ctx: Context) -> None:
    ctx.out("Qué significa para hacer scalping:")
    ctx.out(f"  - El precio tiene que moverse {pct(loss)} a tu favor solo para quedar igual")
    ctx.out(f"    (si partes de USDT y compras TAO primero: {pct(breakeven_rise_buy_first(loss))}).")
    for gain, stop in ((0.005, 0.005), (0.02, 0.02), (0.05, 0.03)):
        needed = breakeven_win_rate(loss, gain, stop)
        if needed > 1:
            verdict = "pierdes aunque aciertes el 100 % de las veces"
        else:
            verdict = f"necesitas acertar el {pct(needed, 0)} de las veces solo para empatar"
        ctx.out(f"  - Objetivo +{pct(gain, 1)} / stop -{pct(stop, 1)}: {verdict}.")
    left = [f"tras {n}: {pct(compound(1.0, -loss, n), 0)}" for n in (10, 25, 50, 100)]
    ctx.out(f"  - Sin una ventaja real, cada ida y vuelta resta {pct(loss)}. Capital restante " + ", ".join(left) + ".")


def cmd_costo(args: argparse.Namespace, ctx: Context) -> int:
    quotes = args.contra or list(DEFAULT_QUOTES)
    amounts = args.monto or [Decimal(a) for a in DEFAULT_AMOUNTS]
    rows = measure_many(ctx.client_factory(), "tao", quotes, amounts)
    ctx.out("Costo real de una ida y vuelta en ChangeNOW (TAO -> X -> TAO), con las cotizaciones de este momento:\n")
    ctx.out(f"  {'contra':10} {'TAO entra':>10} {'recibes':>16} {'TAO vuelve':>12} {'pérdida':>9}  demora por tramo")
    for row in rows:
        if row.trip is None:
            ctx.out(f"  {row.quote:10} {num(row.amount):>10} {'-':>16} {'-':>12} {'-':>9}  {row.error}")
            continue
        speed = f"{row.speed_minutes} min" if row.speed_minutes else "?"
        ctx.out(
            f"  {row.quote:10} {num(row.amount):>10} {num(row.trip.quote_out):>16} "
            f"{num(row.trip.amount_back):>12} {pct(row.trip.loss):>9}  {speed}"
        )
    best = best_row(rows)
    if best is None:
        raise UserError("ChangeNOW no devolvió ninguna cotización; revisa los tickers con 'tao-wallet monedas'.")
    ctx.out(f"\nMejor caso: {pct(best.trip.loss)} ({num(best.amount)} TAO contra {best.quote}).")
    ctx.out("Son estimados de tasa flotante: el resultado real puede ser peor si el precio se mueve durante el swap.\n")
    _explain_cost(best.trip.loss, ctx)
    return 0


def _measured_cost(ctx: Context) -> float:
    rows = measure_many(ctx.client_factory(), "tao", DEFAULT_QUOTES[:2], [Decimal("2")])
    best = best_row(rows)
    if best is None:
        raise UserError("No pude medir el costo en ChangeNOW; pásalo con --costo (por ejemplo --costo 2.4).")
    return best.trip.loss


def cmd_meta(args: argparse.Namespace, ctx: Context) -> int:
    capital, target = float(args.capital), float(args.objetivo)
    if args.costo is None:
        cost = _measured_cost(ctx)
        ctx.out(f"Costo por ida y vuelta medido ahora en ChangeNOW: {pct(cost)}")
    else:
        cost = args.costo
        ctx.out(f"Costo por ida y vuelta: {pct(cost)}")
    ctx.out(f"Capital: {num(capital)} TAO  ->  objetivo: {num(target)} TAO (x{target / capital:.1f})\n")
    if capital >= target:
        ctx.out("Ya tienes el objetivo.")
        return 0

    gain, stop = args.ganancia, args.stop
    needed = breakeven_win_rate(cost, gain, stop)
    ctx.out(f"Operación tipo: objetivo +{pct(gain, 1)}, stop -{pct(stop, 1)} (antes de costos).")
    if needed > 1:
        ctx.out("  Con este costo no existe porcentaje de acierto que la haga rentable: el objetivo no paga el costo.")
    else:
        ctx.out(f"  Acierto mínimo para no perder: {pct(needed, 1)}")
    ctx.out("")
    ctx.out(f"  {'acierto':>8} {'por operación':>14} {'operaciones hasta el objetivo':>30} {'o hasta perder la mitad':>24}")
    rates = sorted({0.4, 0.5, 0.55, 0.6, 0.7, 0.8} | ({args.acierto} if args.acierto is not None else set()))
    for rate in rates:
        growth = expected_growth_per_trade(rate, gain, stop, cost)
        to_target = trades_to_target(capital, target, growth)
        to_half = trades_until_fraction_left(growth, 0.5)
        mark = "  <- tu supuesto" if args.acierto is not None and rate == args.acierto else ""
        ctx.out(
            f"  {pct(rate, 0):>8} {pct(growth, 2):>14} {count(to_target):>30} "
            f"{('-' if math.isinf(to_half) else count(to_half)):>24}{mark}"
        )
    ctx.out("")
    ctx.out("Son cuentas, no un pronóstico: nadie conoce su acierto real hasta medirlo con cientos de operaciones,")
    ctx.out("y la mayoría de quienes hacen trading de corto plazo pierde dinero incluso con comisiones bajas.")
    return 0


def cmd_historia(args: argparse.Namespace, ctx: Context) -> int:
    cost = args.costo if args.costo is not None else _measured_cost(ctx)
    minutes = args.dias * 1440
    ctx.out(f"Descargando {args.dias} días de velas de 1 minuto de {args.simbolo.upper()}...")
    try:
        candles = ctx.candles(args.simbolo, minutes, end_ms=ctx.now_ms())
    except HttpError as exc:
        raise UserError(f"No pude descargar el historial: {exc}") from None
    closes = [c.close for c in candles]
    if len(closes) < 120:
        raise UserError("Muy pocas velas para analizar (¿símbolo correcto? por ejemplo TAOUSDT).")
    delay = args.demora
    scenarios = [
        Scenario(f"ChangeNOW ({pct(cost)} ida y vuelta, {delay} min por tramo)", leg_cost_from_round_trip(cost), delay),
        Scenario("Exchange con libro de órdenes (0.1 % por tramo, inmediato)", 0.001, 0),
    ]
    report = history_report(closes, round_trip_cost=cost, horizons=(5, 15, 30, 60, 240, 1440), scenarios=scenarios)
    change = report.last_price / report.first_price - 1.0
    ctx.out(
        f"{report.bars} velas. Precio: {num(report.first_price, 2)} -> {num(report.last_price, 2)} "
        f"({change * 100:+.1f} % en el período)\n"
    )
    ctx.out(f"¿Cada cuánto se mueve el precio más que el costo de ida y vuelta ({pct(cost)})?\n")
    ctx.out(f"  {'ventana':>9} {'mov. típico':>12} {'p90':>8} {'p99':>8} {'veces que supera el costo':>27}")
    for w in report.windows:
        label = f"{w.horizon} min" if w.horizon < 60 else f"{w.horizon // 60} h"
        ctx.out(
            f"  {label:>9} {pct(w.median_abs_move):>12} {pct(w.p90_abs_move):>8} {pct(w.p99_abs_move):>8} "
            f"{pct(w.share_above_cost):>27}"
        )
    ctx.out("\n  ('supera el costo' cuenta subidas y bajadas; para ganar además hay que acertar la dirección.)")
    ctx.out("\nTecho teórico: un trader que conociera el futuro, empezando con 1 TAO:\n")
    days = max(report.bars / 1440.0, 1e-9)
    for scenario, oracle in report.oracles:
        ctx.out(f"  {scenario.name}")
        ctx.out(
            f"      terminaría con {oracle.final_base:,.2f} TAO usando {oracle.round_trips:.0f} idas y vueltas "
            f"({oracle.round_trips / days:.1f} por día)"
        )
    ctx.out("\n  Nadie conoce el futuro: una estrategia real captura una fracción pequeña de ese techo.")
    ctx.out("  Si el techo permite pocas operaciones por día, eso ya no es scalping sino swing trading.")
    return 0


def cmd_simular(args: argparse.Namespace, ctx: Context) -> int:
    client = ctx.client_factory()
    config = PaperConfig(
        base="tao",
        quote=args.contra,
        size=args.monto,
        entry=args.entrada,
        take=args.ganancia,
        stop=args.stop,
        ema_span=args.media,
        warmup=args.calentamiento,
        fill_delay=args.demora,
        max_hold=args.max_espera,
    )

    def quote(amount: Decimal, src: str, dst: str) -> Decimal:
        return client.estimate(amount, src, dst).amount_out

    trader = PaperTrader(config, quote)
    ctx.out("SIMULACIÓN EN PAPEL: no se mueve ningún fondo. Cotizaciones reales de ChangeNOW.")
    ctx.out(
        f"{num(config.size)} TAO contra {config.quote}; vender si sube {pct(config.entry, 1)} sobre su media, "
        f"recomprar con +{pct(config.take, 1)} o -{pct(config.stop, 1)}. Ctrl-C para terminar.\n"
    )
    deadline = ctx.monotonic() + args.duracion
    errors = 0
    try:
        while True:
            try:
                events = trader.step()
                errors = 0
            except ChangeNowError as exc:
                errors += 1
                ctx.err(f"  (cotización falló: {exc})")
                if errors >= 5:
                    raise UserError("Cinco cotizaciones fallidas seguidas; detengo la simulación.") from None
                events = []
            for event in events:
                if event.kind == "sell":
                    ctx.out(f"  #{event.poll} VENTA   {num(event.base_amount)} TAO -> {num(event.quote_amount)} {config.quote}")
                else:
                    trade = trader.trades[-1]
                    ctx.out(
                        f"  #{event.poll} COMPRA  {num(event.quote_amount)} {config.quote} -> {num(event.base_amount)} TAO "
                        f"[{event.reason}] resultado {trade.pnl:+.6f} TAO"
                    )
            if args.verboso and not events and trader.last_rate is not None:
                ctx.out(f"  #{trader.polls} {trader.state}: 1 TAO = {trader.last_rate:.4f} {config.quote}")
            if ctx.monotonic() + args.intervalo > deadline:
                break
            ctx.sleep(args.intervalo)
    except KeyboardInterrupt:
        ctx.out("\nInterrumpido.")

    summary = trader.summary()
    try:
        final = trader.mark_to_market()
    except ChangeNowError:
        final = None
    ctx.out(f"\nConsultas: {summary['polls']}. Idas y vueltas: {summary['round_trips']} "
            f"(ganadas {summary['wins']}, perdidas {summary['losses']}).")
    if final is not None:
        change = float(final / config.size) - 1.0
        where = "" if trader.state == "base" else " (cerrando la posición abierta al precio actual)"
        ctx.out(f"Empezaste con {num(config.size)} TAO y terminarías con {num(final)} TAO: {change * 100:+.2f} %{where}.")
    ctx.out("Pocas horas de simulación no prueban nada; sirve para ver cuánto pesa el costo en cada operación.")
    return 0


# --------------------------------------------------------------------------
# parser
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tao-wallet",
        description="Billetera TAO (Bittensor) de autocustodia, swaps por ChangeNOW y análisis de costos de scalping.",
    )
    parser.add_argument("--version", action="version", version=f"tao-wallet {__version__}")
    sub = parser.add_subparsers(dest="comando", metavar="comando")

    p = sub.add_parser("monedas", help="lista las monedas que ChangeNOW puede intercambiar")
    p.add_argument("--buscar", help="filtra por ticker o nombre (ej. usdt)")
    p.set_defaults(func=cmd_monedas)

    p = sub.add_parser("cotizar", help="cuánto recibirías por un swap (no mueve fondos)")
    p.add_argument("monto", type=_positive_decimal)
    p.add_argument("de", help="ticker de origen (ej. tao)")
    p.add_argument("a", help="ticker de destino (ej. usdtbsc)")
    p.set_defaults(func=cmd_cotizar)

    p = sub.add_parser("costo", help="mide el costo real de una ida y vuelta TAO -> X -> TAO")
    p.add_argument("--contra", action="append", help="ticker contra el que medir (repetible)")
    p.add_argument("--monto", action="append", type=_positive_decimal, help="monto en TAO (repetible)")
    p.set_defaults(func=cmd_costo)

    p = sub.add_parser("meta", help="cuentas para llegar a un objetivo de TAO haciendo trading")
    p.add_argument("--capital", type=_positive_decimal, required=True, help="TAO con los que empiezas")
    p.add_argument("--objetivo", type=_positive_decimal, default=Decimal("100"), help="TAO que quieres (100)")
    p.add_argument("--costo", type=_percent, help="costo por ida y vuelta en %% (si falta, se mide en ChangeNOW)")
    p.add_argument("--ganancia", type=_percent, default=0.03, help="objetivo por operación en %% (3)")
    p.add_argument("--stop", type=_percent, default=0.02, help="pérdida máxima por operación en %% (2)")
    p.add_argument("--acierto", type=_percent, help="tu porcentaje de acierto supuesto en %%")
    p.set_defaults(func=cmd_meta)

    p = sub.add_parser("historia", help="compara los movimientos históricos de TAO con el costo de operar")
    p.add_argument("--dias", type=_positive_int, default=30)
    p.add_argument("--simbolo", default="TAOUSDT")
    p.add_argument("--costo", type=_percent, help="costo por ida y vuelta en %% (si falta, se mide en ChangeNOW)")
    p.add_argument("--demora", type=_positive_int, default=10, help="minutos que tarda cada tramo del swap (10)")
    p.set_defaults(func=cmd_historia)

    p = sub.add_parser("simular", help="scalping EN PAPEL con cotizaciones reales (no mueve fondos)")
    p.add_argument("--monto", type=_positive_decimal, default=Decimal("1"), help="TAO a operar (1)")
    p.add_argument("--contra", default="usdtbsc")
    p.add_argument("--intervalo", type=float, default=30.0, help="segundos entre consultas (30)")
    p.add_argument("--duracion", type=float, default=3600.0, help="segundos que corre (3600)")
    p.add_argument("--entrada", type=_percent, default=0.01, help="vender si sube este %% sobre su media (1)")
    p.add_argument("--ganancia", type=_percent, default=0.005, help="recomprar con este %% de ganancia neta (0.5)")
    p.add_argument("--stop", type=_percent, default=0.03, help="recomprar con este %% de pérdida (3)")
    p.add_argument("--media", type=_positive_int, default=20, help="consultas de la media móvil (20)")
    p.add_argument("--calentamiento", type=_positive_int, default=5, help="consultas antes de operar (5)")
    p.add_argument("--demora", type=int, default=1, help="consultas entre la señal y la ejecución (1)")
    p.add_argument("--max-espera", dest="max_espera", type=_positive_int, help="máximo de consultas esperando recompra")
    p.add_argument("--verboso", action="store_true", help="muestra cada consulta")
    p.set_defaults(func=cmd_simular)

    return parser


def main(argv: "Sequence[str] | None" = None, ctx: "Context | None" = None) -> int:
    ctx = ctx or Context()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args, ctx) or 0)
    except KeyboardInterrupt:
        ctx.err("\nCancelado.")
        return 130
    except (UserError, ChangeNowError, ValueError) as exc:
        ctx.err(f"Error: {exc}")
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
