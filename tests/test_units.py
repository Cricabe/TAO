from decimal import Decimal

import pytest

from taowallet.units import U64_MAX, format_tao, rao_to_tao, tao_to_rao


def test_exact_conversions():
    assert tao_to_rao("1") == 1_000_000_000
    assert tao_to_rao(Decimal("0.000000001")) == 1
    assert tao_to_rao("0.1") + tao_to_rao("0.2") == tao_to_rao("0.3")
    assert tao_to_rao("123.456789012") == 123_456_789_012
    assert tao_to_rao(2) == 2_000_000_000
    assert tao_to_rao("1e-9") == 1
    assert rao_to_tao(1_500_000_000) == Decimal("1.5")


@pytest.mark.parametrize("bad", ["0.0000000001", "-1", "nan", "inf", "abc", "", str(U64_MAX)])
def test_rejects_amounts_it_cannot_represent(bad):
    with pytest.raises(ValueError):
        tao_to_rao(bad)


def test_rejects_floats_and_non_ints():
    with pytest.raises(TypeError):
        tao_to_rao(0.1)
    with pytest.raises(TypeError):
        rao_to_tao(1.0)
    with pytest.raises(TypeError):
        rao_to_tao(True)
    with pytest.raises(ValueError):
        rao_to_tao(-1)


def test_format():
    assert format_tao(0) == "0"
    assert format_tao(1) == "0.000000001"
    assert format_tao(1_500_000_000) == "1.5"
    assert format_tao(100 * 10**9) == "100"
