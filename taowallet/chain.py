"""What a transfer needs from the network: balance, fee, minimum, and the send itself.

Reading a balance uses only the standard library (``rpc.py``).  Everything
that has to build or sign a transaction uses the official ``bittensor``
package, imported lazily so that ``saldo`` works without it.

A transfer moves money and cannot be undone, so ``transfer``:

* builds the transaction with the library, then checks byte by byte that it
  carries exactly the destination and amount it was asked for before signing;
* signs with a short validity window (``ERA_PERIOD`` blocks), so a transaction
  that did not get in cannot show up later;
* submits exactly once and never retries.  When the outcome cannot be
  confirmed it says so, with the transaction hash, instead of guessing.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from . import rpc, ss58
from .errors import ChainError

ERA_PERIOD = 64  # blocks a signed transfer stays valid (~13 minutes at 12 s per block)
BLOCK_SECONDS = 12
SUBMIT_TIMEOUT = 300.0  # seconds waiting for the final confirmation
CONNECT_TIMEOUT = 45.0
FINNEY_GENESIS = "0x2f0555cc76fc2840a25a6ea3b9637146806f1f44b090c175ffde2a7e5ab36c03"
U64_MAX = 2**64 - 1

_INSTALL_HINT = "Faltan las librerías de red. Instálalas con:  pip install 'taowallet[wallet]'"
_existential_deposit: "dict[str, int]" = {}


@dataclass(frozen=True)
class TransferResult:
    tx_hash: str
    block_hash: "str | None" = None
    extrinsic_id: "str | None" = None  # "<block number>-<index>", as explorers show it
    fee_rao: "int | None" = None
    explorer_url: "str | None" = None


class _PublicOnly:
    """An account we can quote fees for but cannot sign with (no key loaded)."""

    crypto_type = 1  # sr25519

    def __init__(self, address: str):
        self.ss58_address = address
        self.public_key = ss58.decode(address)

    def sign(self, payload: bytes) -> bytes:
        raise ChainError("Esta vista de la cuenta no puede firmar.")


def _bt() -> Any:
    try:
        import bittensor
    except ImportError as exc:
        raise ChainError(f"{_INSTALL_HINT}  ({exc})") from None
    return bittensor


def ws_url(endpoint: "str | None") -> str:
    """The WebSocket form of an endpoint (the signing library only speaks ws/wss)."""
    url = rpc.resolve_endpoint(endpoint)
    if url.startswith("https://"):
        return "wss://" + url[len("https://") :]
    if url.startswith("http://"):
        return "ws://" + url[len("http://") :]
    return url


def compact(value: int) -> bytes:
    """SCALE compact encoding of an unsigned integer."""
    if value < 0:
        raise ValueError("compact() no admite negativos")
    if value < 1 << 6:
        return bytes([value << 2])
    if value < 1 << 14:
        return ((value << 2) | 1).to_bytes(2, "little")
    if value < 1 << 30:
        return ((value << 2) | 2).to_bytes(4, "little")
    size = (value.bit_length() + 7) // 8
    return bytes([((size - 4) << 2) | 3]) + value.to_bytes(size, "little")


def transfer_arguments(dest: str, amount_rao: int) -> bytes:
    """The argument bytes of ``Balances.transfer_keep_alive(dest, value)``."""
    return b"\x00" + ss58.decode(dest) + compact(amount_rao)


def _check_request(dest: str, amount_rao: int) -> None:
    try:
        ss58.decode(dest)
    except ss58.Ss58Error as exc:
        raise ChainError(f"Dirección de destino inválida: {exc}") from None
    if isinstance(amount_rao, bool) or not isinstance(amount_rao, int) or not 0 < amount_rao <= U64_MAX:
        raise ChainError("Monto inválido.")


def check_unsigned(unsigned: Any, *, sender: str, dest: str, amount_rao: int, endpoint_url: str) -> None:
    """Refuse to sign anything that is not exactly the transfer that was confirmed."""
    call = bytes(unsigned.call_data)
    payload = bytes(unsigned.payload)
    if len(call) < 3 or call[2:] != transfer_arguments(dest, amount_rao):
        raise ChainError(
            "La transacción armada no coincide con el destino y monto confirmados. No se firmó ni se envió nada."
        )
    if not payload.startswith(call):
        raise ChainError("El contenido a firmar no contiene la transferencia esperada. No se firmó nada.")
    if unsigned.address != sender:
        raise ChainError("La transacción armada usa otra cuenta de origen. No se firmó nada.")
    if not isinstance(unsigned.era, dict) or not unsigned.era.get("period"):
        raise ChainError("La transacción armada no tiene vencimiento. No se firmó nada.")
    if endpoint_url == rpc.FINNEY and str(unsigned.genesis_hash).lower() != FINNEY_GENESIS:
        raise ChainError("El nodo no pertenece a la red principal de Bittensor. No se firmó nada.")


def _client(endpoint: "str | None") -> Any:
    return _bt().Subtensor(ws_url(endpoint))


def _run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def _reason(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    return f"{type(exc).__name__}: {text[:300]}" if text else type(exc).__name__


def balance_rao(address: str, endpoint: "str | None" = None) -> int:
    """Free balance in rao."""
    return rpc.balance_rao(address, endpoint)


async def _quote(sender: str, dest: str, amount_rao: int, endpoint: "str | None") -> "tuple[int, int]":
    bt = _bt()
    async with _client(endpoint) as client:
        deposit = int(await client.constant(bt.constants.Balances.ExistentialDeposit))
        intent = bt.Transfer(dest_ss58=dest, amount_tao=bt.Balance.from_rao(amount_rao))
        plan = await client.plan(intent, _PublicOnly(sender), period=ERA_PERIOD)
        return int(plan.fee.rao), deposit


def _read(coroutine: Any, what: str) -> Any:
    try:
        return _run(asyncio.wait_for(coroutine, CONNECT_TIMEOUT))
    except ChainError:
        raise
    except (asyncio.TimeoutError, TimeoutError):
        raise ChainError(f"La red Bittensor no respondió a tiempo ({what}).") from None
    except Exception as exc:  # the library raises its own error families
        raise ChainError(f"No pude consultar la red Bittensor ({what}): {_reason(exc)}") from None


def estimate_fee_rao(sender: str, dest: str, amount_rao: int, endpoint: "str | None" = None) -> int:
    """Network fee for this exact transfer, asked from the chain (it varies with congestion)."""
    _check_request(dest, amount_rao)
    fee, deposit = _read(_quote(sender, dest, amount_rao, endpoint), "comisión")
    _existential_deposit[ws_url(endpoint)] = deposit
    return fee


async def _constant_deposit(endpoint: "str | None") -> int:
    bt = _bt()
    async with _client(endpoint) as client:
        return int(await client.constant(bt.constants.Balances.ExistentialDeposit))


def existential_deposit_rao(endpoint: "str | None" = None) -> int:
    """Smallest balance an account may keep; a normal transfer cannot leave less."""
    url = ws_url(endpoint)
    if url not in _existential_deposit:
        _existential_deposit[url] = _read(_constant_deposit(endpoint), "depósito mínimo")
    return _existential_deposit[url]


async def _signed_hash(client: Any, unsigned: Any, signature: bytes) -> "str | None":
    """Hash of the signed transaction, to be able to look it up whatever happens next."""
    try:
        signed = await client._substrate.raw.attach_signature(unsigned, signature)
        value = str(signed.extrinsic_hash)
    except Exception:
        return None
    return value if value.startswith("0x") else None


def _unknown_outcome(tx_hash: "str | None", detail: str) -> ChainError:
    minutes = ERA_PERIOD * BLOCK_SECONDS // 60 + 2
    reference = f" Hash de la transacción: {tx_hash}." if tx_hash else ""
    return ChainError(
        "No pude confirmar si la transferencia entró a la red. NO la repitas todavía: "
        f"espera {minutes} minutos (después de ese plazo ya no puede ejecutarse) y revisa tu saldo "
        f"con 'tao-wallet saldo' antes de decidir.{reference} Detalle: {detail}"
    )


async def _transfer(signer: Any, dest: str, amount_rao: int, endpoint: "str | None") -> TransferResult:
    bt = _bt()
    url = ws_url(endpoint)
    sender = signer.ss58_address
    try:
        client_context = _client(endpoint)
        client = await asyncio.wait_for(client_context.__aenter__(), CONNECT_TIMEOUT)
    except Exception as exc:
        raise ChainError(f"No pude conectar con la red Bittensor; no se envió nada. ({_reason(exc)})") from None
    try:
        try:
            call = await client.compose(bt.calls.Balances.transfer_keep_alive(dest=dest, value=amount_rao))
            unsigned = await client.prepare_call(call, address=sender, period=ERA_PERIOD)
            check_unsigned(unsigned, sender=sender, dest=dest, amount_rao=amount_rao, endpoint_url=url)
            signature = bytes(signer.sign(bytes(unsigned.payload)))
            if not signer.verify(bytes(unsigned.payload), signature):
                raise ChainError("La firma generada no es válida. No se envió nada.")
            tx_hash = await _signed_hash(client, unsigned, signature)
        except ChainError:
            raise
        except Exception as exc:
            raise ChainError(f"No pude preparar la transferencia; no se envió nada. ({_reason(exc)})") from None

        # From here on the transaction may reach the network: one attempt, no retries.
        try:
            result = await asyncio.wait_for(
                client.submit_signature(unsigned, signature, wait_for_inclusion=True, wait_for_finalization=True),
                SUBMIT_TIMEOUT,
            )
        except (asyncio.TimeoutError, TimeoutError):
            raise _unknown_outcome(tx_hash, "se agotó el tiempo de espera") from None
        except Exception as exc:
            raise _unknown_outcome(tx_hash, _reason(exc)) from None

        if not result.success:
            detail = " ".join(str(result.message or result.error or "sin detalle").split())[:300]
            if (result.data or {}).get("submission_outcome_unknown"):
                raise _unknown_outcome(tx_hash, detail)
            if result.block_hash:
                where = result.extrinsic_id or result.block_hash
                raise ChainError(
                    f"La red incluyó la transacción ({where}) pero la transferencia FALLÓ: {detail}. "
                    "Los fondos no se movieron; la comisión de red sí se cobró."
                )
            raise ChainError(f"La red rechazó la transferencia; no se envió nada. Motivo: {detail}")
        fee = getattr(result.fee, "rao", None)
        return TransferResult(
            tx_hash=tx_hash or result.extrinsic_id or "",
            block_hash=result.block_hash,
            extrinsic_id=result.extrinsic_id,
            fee_rao=int(fee) if fee is not None else None,
            explorer_url=result.explorer_url,
        )
    finally:
        try:
            await asyncio.wait_for(client_context.__aexit__(None, None, None), 10)
        except Exception:
            pass


def transfer(signer: Any, dest: str, amount_rao: int, endpoint: "str | None" = None) -> TransferResult:
    """Sign and send ``amount_rao`` to ``dest`` and wait until the network finalizes it.

    ``signer`` is an unlocked key from ``wallet.unlock``.  The sender keeps at
    least the existential deposit (``transfer_keep_alive``).  Raises
    ``ChainError`` with a message that says whether anything was sent.
    """
    _check_request(dest, amount_rao)
    if dest == signer.ss58_address:
        raise ChainError("El destino es la misma cuenta de origen.")
    return _run(_transfer(signer, dest, amount_rao, endpoint))
