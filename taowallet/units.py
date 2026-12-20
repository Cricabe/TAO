"""Exact TAO <-> rao conversion.  1 TAO = 1_000_000_000 rao (9 decimals)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

RAO_PER_TAO = 10**9
U64_MAX = 2**64 - 1


def tao_to_rao(amount: "Decimal | str | int") -> int:
    """Convert a TAO amount to an integer number of rao, refusing to round."""
    if isinstance(amount, float):
        raise TypeError("usa Decimal o str para montos, no float")
    try:
        value = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    except InvalidOperation:
        raise ValueError(f"monto inválido: {amount!r}") from None
    if not value.is_finite():
        raise ValueError(f"monto inválido: {amount!r}")
    if value < 0:
        raise ValueError("el monto no puede ser negativo")
    scaled = value * RAO_PER_TAO
    if scaled != scaled.to_integral_value():
        raise ValueError("TAO tiene como máximo 9 decimales")
    rao = int(scaled)
    if rao > U64_MAX:
        raise ValueError("monto demasiado grande")
    return rao


def rao_to_tao(rao: int) -> Decimal:
    if isinstance(rao, bool) or not isinstance(rao, int):
        raise TypeError("rao debe ser un entero")
    if rao < 0:
        raise ValueError("rao no puede ser negativo")
    return Decimal(rao) / RAO_PER_TAO


def format_tao(rao: int) -> str:
    """Human format with all significant decimals, e.g. '1.5' or '0.000000001'."""
    text = f"{rao_to_tao(rao):.9f}".rstrip("0").rstrip(".")
    return text or "0"
