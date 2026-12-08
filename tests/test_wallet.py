"""wallet.py against the real key library, with throwaway keys in a temp directory.

Each key derivation is deliberately slow (~2 s, ~512 MB), so one wallet is
created per module and reused.
"""

import contextlib
import io
import os
import shutil
import stat

import pytest

pytest.importorskip("bittensor", reason="needs the optional wallet libraries: pip install 'taowallet[wallet]'")

from taowallet import ss58, wallet  # noqa: E402
from taowallet.errors import WalletError  # noqa: E402

PASSWORD = "throwaway-test-password"
# The public Substrate development phrase: a known vector, never a real wallet.
DEV_PHRASE = "bottom drive obey lake curtain smoke basket hold race lonely fit walk"
DEV_ADDRESS = "5DfhGyQdFobKM8NsWvEeAKk5EQQgYe9AydgJ7rMB6E1EqRzV"


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("wallets"))
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        info, mnemonic = wallet.create("demo", root, PASSWORD)
    return {"root": root, "info": info, "mnemonic": mnemonic, "printed": printed.getvalue()}


@pytest.fixture(scope="module")
def restored(made):
    with contextlib.redirect_stdout(io.StringIO()) as printed:
        info = wallet.restore("dev", made["root"], "  " + DEV_PHRASE.upper().replace(" ", "   ") + "\n", PASSWORD + "-2")
    return {"info": info, "printed": printed.getvalue()}


def test_create_returns_a_tao_address_and_a_phrase(made):
    info, words = made["info"], made["mnemonic"].split()
    assert info.name == "demo"
    assert info.path == os.path.join(made["root"], "demo")
    assert len(ss58.decode(info.address)) == 32 and info.address.startswith("5")
    assert len(words) == 12 and len(set(words)) > 6


def test_the_phrase_is_never_printed_nor_written_in_clear(made):
    assert made["printed"] == ""
    first_words = " ".join(made["mnemonic"].split()[:3]).encode()
    for folder, _dirs, files in os.walk(made["root"]):
        for name in files:
            with open(os.path.join(folder, name), "rb") as handle:
                assert first_words not in handle.read()


def test_key_files_are_private_and_encrypted(made):
    directory = made["info"].path
    assert sorted(os.listdir(directory)) == ["coldkey", "coldkeypub.txt"]
    assert mode(directory) == 0o700
    assert mode(os.path.join(directory, "coldkey")) == 0o600
    with open(os.path.join(directory, "coldkey"), "rb") as handle:
        assert handle.read(5) == b"$NACL"


def test_public_data_needs_no_password(made):
    assert wallet.exists("demo", made["root"]) and not wallet.exists("ghost", made["root"])
    assert wallet.info("demo", made["root"]) == made["info"]
    assert made["info"] in wallet.list_wallets(made["root"])
    with pytest.raises(WalletError, match="No existe la billetera 'ghost'"):
        wallet.info("ghost", made["root"])


def test_list_wallets_ignores_strangers_and_missing_roots(made, tmp_path):
    os.makedirs(os.path.join(made["root"], "not-a-wallet"), exist_ok=True)
    assert "not-a-wallet" not in [item.name for item in wallet.list_wallets(made["root"])]
    assert wallet.list_wallets(str(tmp_path / "nothing-here")) == []


def test_unlock_gives_a_working_signer(made):
    signer = wallet.unlock("demo", made["root"], PASSWORD)
    assert signer.ss58_address == made["info"].address
    signature = signer.sign(b"payload")
    assert len(bytes(signature)) == 64 and signer.verify(b"payload", signature)
    assert not signer.verify(b"another payload", signature)


def test_wrong_or_empty_password_is_refused(made):
    with pytest.raises(WalletError, match="Contraseña incorrecta"):
        wallet.unlock("demo", made["root"], PASSWORD + "x")
    with pytest.raises(WalletError, match="vacía"):
        wallet.unlock("demo", made["root"], "")


def test_restore_derives_the_standard_address(restored):
    assert restored["info"].address == DEV_ADDRESS
    assert restored["printed"] == ""


def test_restored_wallet_opens_only_with_its_own_password(made, restored):
    assert wallet.unlock("dev", made["root"], PASSWORD + "-2").ss58_address == DEV_ADDRESS
    with pytest.raises(WalletError, match="Contraseña incorrecta"):
        wallet.unlock("dev", made["root"], PASSWORD)


def test_nothing_is_ever_overwritten(made):
    before = open(os.path.join(made["info"].path, "coldkey"), "rb").read()
    with pytest.raises(WalletError, match="no se sobrescribe"):
        wallet.create("demo", made["root"], PASSWORD)
    with pytest.raises(WalletError, match="no se sobrescribe"):
        wallet.restore("demo", made["root"], DEV_PHRASE, PASSWORD)
    assert open(os.path.join(made["info"].path, "coldkey"), "rb").read() == before


@pytest.mark.parametrize("name", ["", ".", "..", "../evil", "a/b", "a\\b", ".hidden", "con espacio", "x" * 65, None])
def test_names_cannot_escape_the_wallets_directory(made, name):
    for action in (
        lambda: wallet.exists(name, made["root"]),
        lambda: wallet.info(name, made["root"]),
        lambda: wallet.create(name, made["root"], PASSWORD),
        lambda: wallet.restore(name, made["root"], DEV_PHRASE, PASSWORD),
        lambda: wallet.unlock(name, made["root"], PASSWORD),
    ):
        with pytest.raises(WalletError, match="Nombre de billetera inválido"):
            action()


def test_bad_inputs_leave_nothing_on_disk(made):
    root = made["root"]
    with pytest.raises(WalletError, match="vacía"):
        wallet.create("empty-pw", root, "")
    with pytest.raises(WalletError, match="12, 15, 18, 21 o 24"):
        wallet.create("odd", root, PASSWORD, words=13)
    with pytest.raises(WalletError, match="12, 15, 18, 21 o 24"):
        wallet.restore("short", root, "uno dos tres", PASSWORD)
    with pytest.raises(WalletError, match="no es válida") as caught:
        wallet.restore("typo", root, DEV_PHRASE.replace("walk", "talk"), PASSWORD)
    assert "bottom" not in str(caught.value)
    for name in ("empty-pw", "odd", "short", "typo"):
        assert not os.path.exists(os.path.join(root, name))


def test_mixed_up_key_files_are_detected(made, restored):
    mixed = os.path.join(made["root"], "mixed")
    shutil.copytree(made["info"].path, mixed)
    shutil.copy(os.path.join(restored["info"].path, "coldkeypub.txt"), os.path.join(mixed, "coldkeypub.txt"))
    assert wallet.info("mixed", made["root"]).address == DEV_ADDRESS
    with pytest.raises(WalletError, match="no corresponde a la dirección guardada"):
        wallet.unlock("mixed", made["root"], PASSWORD)


def test_an_unencrypted_key_is_refused(made):
    from bittensor.wallet import Wallet

    with contextlib.redirect_stdout(io.StringIO()):
        Wallet(name="plain", path=made["root"]).regenerate_coldkey(
            mnemonic=DEV_PHRASE, use_password=False, suppress=True
        )
    with pytest.raises(WalletError, match="SIN cifrar"):
        wallet.unlock("plain", made["root"], PASSWORD)


def test_default_directory_is_the_standard_one():
    assert wallet.wallets_dir(None) == os.path.expanduser("~/.bittensor/wallets")
    assert wallet.wallets_dir("~/x") == os.path.expanduser("~/x")
