"""Local key files, in the same format as the official Bittensor tools.

A wallet is a directory ``<path>/<name>/`` holding ``coldkey`` (the secret,
encrypted with the password) and ``coldkeypub.txt`` (the public address).
``btcli`` reads these files too, so nothing here locks the user in.

The heavy lifting (key derivation, encryption) is done by the official
``bittensor`` package.  This module only narrows it to what a plain TAO
holder needs and closes the ways a secret could leak or be lost:

* the password is always passed explicitly (so the library never falls back
  to a prompt or to the environment) and never empty, and after writing the
  key we decrypt it again to prove that this password opens it;
* the library is never allowed to print the seed phrase or to prompt;
* an existing wallet is never overwritten;
* the seed phrase is returned once to the caller and never stored by us.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

from bittensor.keyfiles import Keypair, KeyfileError, WrongPasswordError
from bittensor.wallet import Wallet

from . import ss58
from .errors import WalletError

DEFAULT_PATH = "~/.bittensor/wallets"
MNEMONIC_LENGTHS = (12, 15, 18, 21, 24)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


@dataclass(frozen=True)
class WalletInfo:
    name: str
    path: str  # the wallet directory
    address: str


def wallets_dir(path: "str | None") -> str:
    return os.path.abspath(os.path.expanduser(path or DEFAULT_PATH))


def _check_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise WalletError(
            "Nombre de billetera inválido: usa letras, números, punto, guion y guion bajo (máximo 64 caracteres)."
        )
    return name


def _check_password(password: str) -> str:
    if not isinstance(password, str) or not password:
        raise WalletError("La contraseña no puede estar vacía.")
    return password


def _wallet(name: str, path: "str | None") -> Wallet:
    return Wallet(name=_check_name(name), path=wallets_dir(path))


def _directory(name: str, path: "str | None") -> str:
    return os.path.join(wallets_dir(path), _check_name(name))


def exists(name: str, path: "str | None") -> bool:
    """True if anything already lives under that wallet name (never overwrite it)."""
    directory = _directory(name, path)
    return any(os.path.lexists(os.path.join(directory, item)) for item in ("coldkey", "coldkeypub.txt"))


def info(name: str, path: "str | None") -> WalletInfo:
    """Public data of a wallet; needs no password."""
    directory = _directory(name, path)
    try:
        address = _wallet(name, path).coldkeypub.ss58_address
    except FileNotFoundError:
        raise WalletError(f"No existe la billetera '{name}' en {wallets_dir(path)}.") from None
    except (KeyfileError, ValueError, OSError) as exc:
        raise WalletError(f"No pude leer la dirección de la billetera '{name}': {exc}") from None
    try:
        ss58.decode(address)
    except ss58.Ss58Error as exc:
        raise WalletError(f"La billetera '{name}' tiene una dirección inválida: {exc}") from None
    return WalletInfo(name=name, path=directory, address=address)


def list_wallets(path: "str | None") -> "list[WalletInfo]":
    root = wallets_dir(path)
    try:
        names = sorted(os.listdir(root))
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise WalletError(f"No pude leer {root}: {exc}") from None
    found = []
    for name in names:
        if not _NAME.fullmatch(name) or not os.path.isfile(os.path.join(root, name, "coldkeypub.txt")):
            continue
        try:
            found.append(info(name, path))
        except WalletError:
            continue
    return found


def unlock(name: str, path: "str | None", password: str) -> Any:
    """Decrypt the key in memory and return it as a signer (``.ss58_address``, ``.sign``).

    Takes a couple of seconds and about 512 MB of RAM: the file is protected
    with a deliberately expensive key-derivation function.
    """
    _check_password(password)
    public = info(name, path)
    wallet = _wallet(name, path)
    try:
        if not wallet.coldkey_file.is_encrypted():
            raise WalletError(
                f"La llave de '{name}' está guardada SIN cifrar. No la uso así: muévela a una "
                "billetera nueva creada con 'tao-wallet crear'."
            )
        keypair = wallet.get_coldkey(password=password)
    except WrongPasswordError:
        raise WalletError("Contraseña incorrecta.") from None
    except FileNotFoundError:
        raise WalletError(f"A la billetera '{name}' le falta el archivo de la llave (coldkey).") from None
    except (KeyfileError, ValueError, OSError) as exc:
        raise WalletError(f"No pude abrir la llave de '{name}': {exc}") from None
    if keypair.ss58_address != public.address:
        raise WalletError(
            f"La llave de '{name}' no corresponde a la dirección guardada ({public.address}). "
            "Los archivos de la billetera fueron alterados o mezclados; no la uses."
        )
    return keypair


def _verify_written(name: str, path: "str | None", password: str, expected_address: str) -> WalletInfo:
    """Prove that the key on disk is encrypted with *this* password and matches the address."""
    keypair = unlock(name, path, password)
    if keypair.ss58_address != expected_address:
        raise WalletError("La llave guardada no corresponde a la frase semilla. No uses esta billetera.")
    return info(name, path)


def create(name: str, path: "str | None", password: str, words: int = 12) -> "tuple[WalletInfo, str]":
    """Create a new encrypted wallet.  Returns its public data and the seed phrase.

    The phrase is the only backup; the caller must show it once and drop it.
    """
    _check_password(password)
    if words not in MNEMONIC_LENGTHS:
        raise WalletError("La frase semilla debe tener 12, 15, 18, 21 o 24 palabras.")
    if exists(name, path):
        raise WalletError(f"Ya existe una billetera llamada '{name}'; no se sobrescribe.")
    box: "list[str]" = []
    try:
        _wallet(name, path).create_new_coldkey(
            n_words=words,
            use_password=True,
            overwrite=False,
            suppress=True,
            save_coldkey_to_env=False,
            coldkey_password=password,
            on_mnemonic=box.append,
        )
    except FileExistsError:
        raise WalletError(f"Ya existe una billetera llamada '{name}'; no se sobrescribe.") from None
    except (KeyfileError, ValueError, OSError) as exc:
        raise WalletError(f"No pude crear la billetera: {exc}") from None
    if len(box) != 1 or len(box[0].split()) != words:
        raise WalletError("La librería no entregó la frase semilla; no uses esta billetera.")
    mnemonic = " ".join(box[0].split())
    expected = Keypair.create_from_mnemonic(mnemonic).ss58_address
    return _verify_written(name, path, password, expected), mnemonic


def restore(name: str, path: "str | None", mnemonic: str, password: str) -> WalletInfo:
    """Rebuild a wallet from its seed phrase, encrypted with ``password``."""
    _check_password(password)
    phrase = " ".join(str(mnemonic).lower().split())
    if len(phrase.split()) not in MNEMONIC_LENGTHS:
        raise WalletError("La frase semilla debe tener 12, 15, 18, 21 o 24 palabras.")
    if exists(name, path):
        raise WalletError(f"Ya existe una billetera llamada '{name}'; no se sobrescribe.")
    try:
        expected = Keypair.create_from_mnemonic(phrase).ss58_address
    except ValueError:
        raise WalletError(
            "La frase semilla no es válida: revisa el orden y la ortografía de las palabras."
        ) from None
    try:
        _wallet(name, path).regenerate_coldkey(
            mnemonic=phrase,
            use_password=True,
            overwrite=False,
            suppress=True,
            save_coldkey_to_env=False,
            coldkey_password=password,
        )
    except FileExistsError:
        raise WalletError(f"Ya existe una billetera llamada '{name}'; no se sobrescribe.") from None
    except (KeyfileError, ValueError, OSError) as exc:
        # Never echo the exception text: it could quote the phrase.
        raise WalletError(f"No pude guardar la billetera importada ({type(exc).__name__}).") from None
    return _verify_written(name, path, password, expected)
