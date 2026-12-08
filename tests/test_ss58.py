import pytest

from taowallet import ss58

ALICE = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
ALICE_PK = bytes.fromhex("d43593c715fdd31c61141abd04a99fd6822c8558854ccde39a5684e7a56da27d")
BOB = "5FHneW46xGXgs5mUiveU4sbTyGBzmstUspZC92UhjJM694ty"
BOB_PK = bytes.fromhex("8eaf04151687736326c9fea17e25fc5287613693c912909cb226aa4794f26a48")
# The same Alice key on Polkadot (prefix 0) and Kusama (prefix 2).
ALICE_POLKADOT = "15oF4uVJwmo4TdGW7VfQxNLavjCXviqxT9S1MgbjMNHr6Sp5"
ALICE_KUSAMA = "HNZata7iMYWmk5RvZRTiAsSDhV8366zq2YGb3tLH5Upf74F"


def test_known_vectors_decode_and_encode():
    assert ss58.decode(ALICE) == ALICE_PK
    assert ss58.decode(BOB) == BOB_PK
    assert ss58.encode(ALICE_PK) == ALICE
    assert ss58.encode(BOB_PK) == BOB
    assert ss58.encode(ALICE_PK, 0) == ALICE_POLKADOT
    assert ss58.encode(ALICE_PK, 2) == ALICE_KUSAMA


def test_other_networks_are_rejected_for_tao():
    assert not ss58.is_valid(ALICE_POLKADOT)
    assert not ss58.is_valid(ALICE_KUSAMA)
    assert ss58.decode(ALICE_POLKADOT, prefix=0) == ALICE_PK
    assert ss58.decode(ALICE_KUSAMA, prefix=None) == ALICE_PK
    with pytest.raises(ss58.Ss58Error, match="otra red"):
        ss58.decode(ALICE_POLKADOT)


def test_single_character_typos_fail_the_checksum():
    for i in range(1, len(ALICE)):
        for replacement in "2Zk":
            if ALICE[i] == replacement:
                continue
            mutated = ALICE[:i] + replacement + ALICE[i + 1 :]
            assert not ss58.is_valid(mutated), mutated


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " " + ALICE,
        ALICE + "\n",
        ALICE[:-1],
        ALICE + "1",
        "0x52908400098527886E0F7030069857D2E4169EE7",
        "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq",
        "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQO",  # 'O' is not base58
        None,
        12345,
    ],
)
def test_garbage_is_rejected(bad):
    assert not ss58.is_valid(bad)


def test_two_byte_prefix_round_trip():
    for prefix in (64, 255, 2254, 16383):
        address = ss58.encode(BOB_PK, prefix)
        assert ss58.decode(address, prefix) == BOB_PK
        assert not ss58.is_valid(address)


def test_encode_validates_input():
    with pytest.raises(ss58.Ss58Error):
        ss58.encode(b"short")
    with pytest.raises(ss58.Ss58Error):
        ss58.encode(ALICE_PK, 16384)
