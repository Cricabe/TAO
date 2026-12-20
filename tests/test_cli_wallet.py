import json
from dataclasses import dataclass
from decimal import Decimal

import pytest

from taowallet import cli, ss58, swap
from taowallet.changenow import ChangeNow
from taowallet.errors import ChainError, WalletError

ME = ss58.encode(bytes(range(32)))
PAYIN = ss58.encode(bytes(range(1, 33)))
OTHER = ss58.encode(bytes(range(2, 34)))
PASSWORD = "correct horse battery"
MNEMONIC = "uno dos tres cuatro cinco seis siete ocho nueve diez once doce"
KEY = "apikey123"


@dataclass(frozen=True)
class Info:
    name: str
    path: str
    address: str


@dataclass(frozen=True)
class Result:
    tx_hash: str
    block_hash: str


class FakeWallet:
    def __init__(self, existing=("default",)):
        self.existing = set(existing)
        self.created = []
        self.restored = []
        self.unlocked = []

    def exists(self, name, path):
        return name in self.existing

    def create(self, name, path, password, words=12):
        self.created.append((name, path, password, words))
        self.existing.add(name)
        return Info(name, f"/w/{name}", ME), MNEMONIC

    def restore(self, name, path, mnemonic, password):
        self.restored.append((name, mnemonic, password))
        return Info(name, f"/w/{name}", ME)

    def info(self, name, path):
        return Info(name, f"/w/{name}", ME)

    def list_wallets(self, path):
        return [Info(n, f"/w/{n}", ME) for n in sorted(self.existing)]

    def unlock(self, name, path, password):
        if password != PASSWORD:
            raise WalletError("Contraseña incorrecta.")
        self.unlocked.append(name)
        return f"signer:{name}"


class FakeChain:
    def __init__(self, balance=5 * 10**9, fee=125_000, ed=500):
        self.balance, self.fee, self.ed = balance, fee, ed
        self.transfers = []
        self.fail = None

    def balance_rao(self, address, endpoint):
        return self.balance

    def estimate_fee_rao(self, sender, dest, amount, endpoint):
        return self.fee

    def existential_deposit_rao(self, endpoint):
        return self.ed

    def transfer(self, signer, dest, amount, endpoint):
        if self.fail:
            raise self.fail
        self.transfers.append((signer, dest, amount, endpoint))
        return Result("0xhash", "0xblock")


class Api:
    """Scripted ChangeNOW v1 API."""

    def __init__(self, statuses=("waiting", "finished"), payin=PAYIN, payin_extra=None, minimum=0.0015):
        self.statuses = list(statuses)
        self.payin, self.payin_extra, self.minimum = payin, payin_extra, minimum
        self.created = []

    def __call__(self, method, url, headers, body):
        if "/v1/min-amount/" in url:
            return 200, json.dumps({"minAmount": self.minimum})
        if "/v1/exchange-amount/" in url:
            amount = float(url.split("/v1/exchange-amount/")[1].split("/")[0])
            pair = url.split("/")[-1].split("?")[0]
            out = amount * 150 if pair.startswith("tao_") else amount / 150
            return 200, json.dumps({"estimatedAmount": out, "transactionSpeedForecast": "1-15"})
        if method == "POST" and "/v1/transactions/" in url:
            sent = json.loads(body)
            self.created.append(sent)
            return 200, json.dumps(
                {
                    "id": "ex1234567890ab",
                    "payinAddress": self.payin,
                    "payoutAddress": sent["address"],
                    "payinExtraId": self.payin_extra,
                    "refundAddress": sent["refundAddress"],
                    "amount": 298.5,
                }
            )
        if "/v1/transactions/ex1234567890ab/" in url:
            status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            return 200, json.dumps(
                {"id": "ex1234567890ab", "status": status, "toCurrency": "usdtbsc", "amountReceive": 297.9,
                 "payinAddress": self.payin, "expectedSendAmount": 2}
            )
        raise AssertionError(f"unexpected {method} {url}")


class Io:
    def __init__(self, inputs=(), secrets=()):
        self.inputs, self.secrets = list(inputs), list(secrets)
        self.lines, self.errors, self.prompts = [], [], []

    def out(self, *parts, **_):
        self.lines.append(" ".join(str(p) for p in parts))

    def err(self, *parts, **_):
        self.errors.append(" ".join(str(p) for p in parts))

    def input(self, prompt):
        self.prompts.append(prompt)
        if not self.inputs:
            raise AssertionError(f"no scripted answer for: {prompt}")
        return self.inputs.pop(0)

    def getpass(self, prompt):
        self.prompts.append(prompt)
        if not self.secrets:
            raise AssertionError(f"no scripted secret for: {prompt}")
        return self.secrets.pop(0)

    @property
    def text(self):
        return "\n".join(self.lines)

    @property
    def errtext(self):
        return "\n".join(self.errors)


def make(tmp_path, *, inputs=(), secrets=(), wallet=None, chain=None, api=None, key=KEY, tty=True):
    io = Io(inputs, secrets)
    api = api or Api()
    clock = {"t": 0.0}

    def sleep(seconds):
        clock["t"] += seconds

    ctx = cli.Context(
        out=io.out,
        err=io.err,
        input=io.input,
        getpass=io.getpass,
        sleep=sleep,
        monotonic=lambda: clock["t"],
        is_tty=lambda: tty,
        env={"TAOWALLET_HOME": str(tmp_path / "home")},
        client_factory=lambda: ChangeNow(api_key=key, transport=api, sleep=lambda s: None),
        wallet=wallet or FakeWallet(),
        chain=chain or FakeChain(),
    )
    return ctx, io, api


# -- crear / importar --------------------------------------------------------


def test_crear_shows_mnemonic_once_and_confirms_backup(tmp_path):
    wallet = FakeWallet(existing=())
    ctx, io, _ = make(tmp_path, wallet=wallet, secrets=[PASSWORD, PASSWORD], inputs=["tres doce"])
    assert cli.main(["crear", "--nombre", "mia"], ctx) == 0
    assert wallet.created == [("mia", None, PASSWORD, 12)]
    assert io.text.count("doce") == 1  # the phrase is printed exactly once
    assert "Respaldo confirmado" in io.text and ME in io.text
    assert cli.CLEAR_SCREEN in io.lines


def test_crear_warns_when_backup_is_not_confirmed(tmp_path):
    wallet = FakeWallet(existing=())
    ctx, io, _ = make(tmp_path, wallet=wallet, secrets=[PASSWORD, PASSWORD], inputs=["x", "y", "z"])
    assert cli.main(["crear"], ctx) == 1
    assert "no confirmaste el respaldo" in io.text


def test_crear_refuses_to_overwrite_and_needs_a_terminal(tmp_path):
    ctx, io, _ = make(tmp_path)
    assert cli.main(["crear"], ctx) == 1
    assert "Ya existe" in io.errtext
    wallet = FakeWallet(existing=())
    ctx, io, _ = make(tmp_path, wallet=wallet, tty=False)
    assert cli.main(["crear"], ctx) == 1
    assert "terminal interactiva" in io.errtext and wallet.created == []


def test_crear_password_rules(tmp_path):
    wallet = FakeWallet(existing=())
    secrets = ["short", PASSWORD, "different", PASSWORD, PASSWORD]
    ctx, io, _ = make(tmp_path, wallet=wallet, secrets=secrets, inputs=["tres doce"])
    assert cli.main(["crear"], ctx) == 0
    assert "Muy corta" in io.text and "No coinciden" in io.text
    wallet = FakeWallet(existing=())
    ctx, io, _ = make(tmp_path, wallet=wallet, secrets=["a", "b", "c"])
    assert cli.main(["crear"], ctx) == 1 and wallet.created == []


def test_importar_normalises_and_never_echoes_the_phrase(tmp_path):
    wallet = FakeWallet(existing=())
    ctx, io, _ = make(tmp_path, wallet=wallet, secrets=["  UNO dos  tres cuatro cinco seis siete ocho nueve diez once doce ", PASSWORD, PASSWORD])
    assert cli.main(["importar", "--nombre", "vieja"], ctx) == 0
    assert wallet.restored == [("vieja", MNEMONIC, PASSWORD)]
    assert "doce" not in io.text and ME in io.text


def test_importar_rejects_wrong_word_count(tmp_path):
    wallet = FakeWallet(existing=())
    ctx, io, _ = make(tmp_path, wallet=wallet, secrets=["solo tres palabras"])
    assert cli.main(["importar"], ctx) == 1
    assert wallet.restored == []


# -- direccion / saldo / billeteras -------------------------------------------


def test_direccion_saldo_billeteras(tmp_path):
    ctx, io, _ = make(tmp_path)
    assert cli.main(["direccion"], ctx) == 0 and io.lines[-1] == ME
    assert cli.main(["saldo"], ctx) == 0 and "Saldo libre: 5 TAO" in io.text
    assert cli.main(["billeteras"], ctx) == 0 and "default" in io.text


def test_saldo_of_other_address_validates_it(tmp_path):
    ctx, io, _ = make(tmp_path)
    assert cli.main(["saldo", "--direccion", OTHER], ctx) == 0
    assert cli.main(["saldo", "--direccion", OTHER[:-1] + "x"], ctx) == 1
    assert "inválida" in io.errtext


def test_missing_wallet_is_explained(tmp_path):
    ctx, io, _ = make(tmp_path, wallet=FakeWallet(existing=()))
    assert cli.main(["direccion"], ctx) == 1
    assert "tao-wallet crear" in io.errtext


# -- enviar -------------------------------------------------------------------


def test_enviar_happy_path(tmp_path):
    chain = FakeChain()
    ctx, io, _ = make(tmp_path, chain=chain, inputs=["ENVIAR"], secrets=[PASSWORD])
    assert cli.main(["enviar", "--a", OTHER, "--monto", "1.5"], ctx) == 0
    assert chain.transfers == [("signer:default", OTHER, 1_500_000_000, None)]
    assert "0xhash" in io.text and "irreversibles" in io.text


def test_enviar_needs_exact_confirmation(tmp_path):
    chain = FakeChain()
    ctx, io, _ = make(tmp_path, chain=chain, inputs=["enviar"])
    assert cli.main(["enviar", "--a", OTHER, "--monto", "1"], ctx) == 1
    assert chain.transfers == [] and "no se envió nada" in io.errtext


@pytest.mark.parametrize(
    "dest,amount,expect",
    [
        ("0x52908400098527886E0F7030069857D2E4169EE7", "1", "inválida"),
        (ME, "1", "propia dirección"),
        (OTHER, "4.9999", "Saldo insuficiente"),  # would leave less than fee + minimum
        (OTHER, "6", "Saldo insuficiente"),
    ],
)
def test_enviar_refuses_before_asking_for_the_password(tmp_path, dest, amount, expect):
    chain = FakeChain()
    ctx, io, _ = make(tmp_path, chain=chain)
    assert cli.main(["enviar", "--a", dest, "--monto", amount], ctx) == 1
    assert expect in io.errtext and chain.transfers == []
    assert not any("Contraseña" in p for p in io.prompts)


def test_enviar_wrong_password_and_chain_failure(tmp_path):
    chain = FakeChain()
    ctx, io, _ = make(tmp_path, chain=chain, inputs=["ENVIAR"], secrets=["nope"])
    assert cli.main(["enviar", "--a", OTHER, "--monto", "1"], ctx) == 1
    assert "Contraseña incorrecta" in io.errtext and chain.transfers == []
    chain.fail = ChainError("la red rechazó la transacción")
    ctx, io, _ = make(tmp_path, chain=chain, inputs=["ENVIAR"], secrets=[PASSWORD])
    assert cli.main(["enviar", "--a", OTHER, "--monto", "1"], ctx) == 1
    assert "rechazó" in io.errtext


def test_enviar_rejects_more_than_nine_decimals(tmp_path):
    ctx, io, _ = make(tmp_path)
    assert cli.main(["enviar", "--a", OTHER, "--monto", "1.0000000001"], ctx) == 1
    assert "9 decimales" in io.errtext


def test_enviar_without_terminal(tmp_path):
    chain = FakeChain()
    ctx, io, _ = make(tmp_path, chain=chain, tty=False)
    assert cli.main(["enviar", "--a", OTHER, "--monto", "1"], ctx) == 1
    assert chain.transfers == []


# -- vender -------------------------------------------------------------------

SELL = ["vender", "--monto", "2", "--por", "usdtbsc", "--recibir-en", "0xMyBscAddress", "--intervalo", "1"]


def test_vender_full_flow_records_everything(tmp_path):
    chain = FakeChain()
    ctx, io, api = make(tmp_path, chain=chain, inputs=["CREAR", "ENVIAR"], secrets=[PASSWORD])
    assert cli.main(SELL, ctx) == 0
    assert api.created[0]["from"] == "tao" and api.created[0]["to"] == "usdtbsc"
    assert api.created[0]["amount"] == "2" and api.created[0]["address"] == "0xMyBscAddress"
    assert api.created[0]["refundAddress"] == ME
    assert chain.transfers == [("signer:default", PAYIN, 2_000_000_000, None)]
    events = [(e["event"], e["id"]) for e in swap.read_journal(ctx.env)]
    assert events == [("created", "ex1234567890ab"), ("deposit_sent", "ex1234567890ab"), ("finished", "ex1234567890ab")]
    assert "Terminado. Recibido: 297.9 USDTBSC" in io.text
    journal = swap.journal_path(ctx.env).read_text()
    assert PASSWORD not in journal and KEY not in journal


def test_vender_journal_is_written_before_the_deposit(tmp_path):
    chain = FakeChain()
    chain.fail = ChainError("sin conexión")
    ctx, io, api = make(tmp_path, chain=chain, inputs=["CREAR", "ENVIAR"], secrets=[PASSWORD])
    assert cli.main(SELL, ctx) == 1
    entries = swap.read_journal(ctx.env)
    assert [e["event"] for e in entries] == ["created"] and entries[0]["payin"] == PAYIN


def test_vender_cancel_creates_nothing(tmp_path):
    chain = FakeChain()
    ctx, io, api = make(tmp_path, chain=chain, inputs=["no"])
    assert cli.main(SELL, ctx) == 1
    assert api.created == [] and chain.transfers == [] and swap.read_journal(ctx.env) == []


def test_vender_needs_api_key_before_anything_else(tmp_path):
    ctx, io, api = make(tmp_path, key="")
    assert cli.main(SELL, ctx) == 1
    assert "CHANGENOW_API_KEY" in io.errtext and api.created == []


def test_vender_below_minimum(tmp_path):
    ctx, io, api = make(tmp_path, api=Api(minimum=5))
    assert cli.main(SELL, ctx) == 1
    assert "mínimo" in io.errtext and api.created == []


@pytest.mark.parametrize(
    "api,expect",
    [
        (Api(payin="0x52908400098527886E0F7030069857D2E4169EE7"), "no es una dirección TAO válida"),
        (Api(payin_extra="12345"), "memo"),
    ],
)
def test_vender_never_deposits_to_a_suspicious_target(tmp_path, api, expect):
    chain = FakeChain()
    ctx, io, _ = make(tmp_path, chain=chain, api=api, inputs=["CREAR"])
    assert cli.main(SELL, ctx) == 1
    assert expect in io.errtext and chain.transfers == []
    assert [e["event"] for e in swap.read_journal(ctx.env)] == ["created"]


def test_vender_sin_enviar_only_creates(tmp_path):
    chain = FakeChain()
    ctx, io, api = make(tmp_path, chain=chain, inputs=["CREAR"])
    assert cli.main(SELL + ["--sin-enviar", "--no-seguir"], ctx) == 0
    assert chain.transfers == [] and PAYIN in io.text and "tao-wallet estado ex1234567890ab" in io.text


def test_vender_failed_swap_returns_error_code(tmp_path):
    ctx, io, api = make(tmp_path, api=Api(statuses=["waiting", "failed"]), inputs=["CREAR", "ENVIAR"], secrets=[PASSWORD])
    assert cli.main(SELL, ctx) == 1
    assert "terminó como 'failed'" in io.text


def test_vender_reports_kyc_hold_without_calling_it_finished(tmp_path):
    ctx, io, api = make(tmp_path, api=Api(statuses=["verifying"]), inputs=["CREAR", "ENVIAR"], secrets=[PASSWORD])
    assert cli.main(SELL + ["--espera", "3"], ctx) == 0
    assert "RETENIDO" in io.text and "Aún no termina" in io.text


def test_vender_rejects_tao_to_tao(tmp_path):
    ctx, io, api = make(tmp_path)
    assert cli.main(["vender", "--monto", "2", "--por", "TAO", "--recibir-en", ME], ctx) == 1


# -- comprar ------------------------------------------------------------------


def test_comprar_pays_out_to_own_wallet(tmp_path):
    ctx, io, api = make(tmp_path, api=Api(payin="0xDepositHere", minimum=11.5), inputs=["CREAR"])
    args = ["comprar", "--monto", "300", "--con", "usdtbsc", "--reembolso", "0xRefund", "--intervalo", "1"]
    assert cli.main(args, ctx) == 0
    sent = api.created[0]
    assert sent["from"] == "usdtbsc" and sent["to"] == "tao" and sent["address"] == ME
    assert sent["refundAddress"] == "0xRefund"
    assert "0xDepositHere" in io.text and "exactamente 300 USDTBSC" in io.text


def test_comprar_shows_memo_and_missing_refund_warning(tmp_path):
    ctx, io, api = make(tmp_path, api=Api(payin="rXrpDeposit", payin_extra="998877"), inputs=["CREAR"])
    assert cli.main(["comprar", "--monto", "300", "--con", "xrp", "--no-seguir"], ctx) == 0
    assert "MEMO / TAG obligatorio: 998877" in io.text and "Sin --reembolso" in io.text


# -- estado / swaps -------------------------------------------------------------


def test_estado_and_swaps(tmp_path):
    ctx, io, api = make(tmp_path, api=Api(statuses=["sending"]))
    assert cli.main(["estado", "ex1234567890ab"], ctx) == 0
    assert "estado: sending" in io.text and PAYIN in io.text
    assert cli.main(["swaps"], ctx) == 0 and "Aún no hay swaps" in io.text
    swap.record({"id": "ex1", "event": "created", "from": "tao", "to": "btc", "amount": "2"}, ctx.env, now=lambda: 0)
    assert cli.main(["swaps"], ctx) == 0
    assert "1970-01-01 00:00 UTC" in io.text and "2 TAO -> BTC" in io.text


def test_estado_seguir(tmp_path):
    ctx, io, api = make(tmp_path, api=Api(statuses=["exchanging", "sending", "finished"]))
    assert cli.main(["estado", "ex1234567890ab", "--seguir", "--intervalo", "1"], ctx) == 0
    assert "Terminado" in io.text
