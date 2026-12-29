"""JSON conversion that handles common Python types."""

import dataclasses
import json
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Any, Optional, Union
from uuid import UUID

from .exceptions import BadRequestError


def _default(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)  # a string keeps Decimal precision
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (set, frozenset)):
        return list(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def to_json(data: Any, indent: Optional[int] = None) -> str:
    """Serialise ``data`` to a JSON string.

    Raises ``ValueError`` for NaN and Infinity, which are not valid JSON.
    """
    return json.dumps(
        data, default=_default, indent=indent, ensure_ascii=False, allow_nan=False
    )


def _reject_constant(name: str) -> None:
    raise ValueError(f"{name} is not valid JSON")


def from_json(text: Union[str, bytes, bytearray]) -> Any:
    """Parse JSON, raising ``BadRequestError`` if it is invalid."""
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except (ValueError, TypeError, RecursionError) as exc:
        raise BadRequestError("Invalid JSON", error_code="INVALID_JSON") from exc


def is_valid_json(text: Union[str, bytes, bytearray]) -> bool:
    try:
        from_json(text)
    except BadRequestError:
        return False
    return True
