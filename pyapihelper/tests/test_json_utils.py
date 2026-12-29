from datetime import date
from decimal import Decimal

import pytest

from pyapihelper import BadRequestError, from_json, is_valid_json, to_json


def test_common_types_are_serialised():
    text = to_json({"on": date(2026, 1, 2), "price": Decimal("9.90"), "tags": {"a"}})
    assert from_json(text) == {"on": "2026-01-02", "price": "9.90", "tags": ["a"]}


@pytest.mark.parametrize("text", ["{bad", "NaN", "", "[" * 100_000, b"\xff", None])
def test_invalid_json(text):
    with pytest.raises(BadRequestError):
        from_json(text)
    assert not is_valid_json(text)


def test_nan_is_not_written():
    with pytest.raises(ValueError):
        to_json(float("nan"))
