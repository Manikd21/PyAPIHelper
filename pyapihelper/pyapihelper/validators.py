"""Validate incoming request data against a simple schema."""

import math
import re
from typing import Any, Callable, Dict, Iterable, Mapping, Optional

from .exceptions import ValidationError

_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def is_email(value: Any) -> bool:
    """Basic shape check. It does not prove that the address exists."""
    # The length limit comes first: the pattern is slow on very long input.
    return (
        isinstance(value, str)
        and len(value) <= 254
        and _EMAIL_RE.fullmatch(value) is not None
    )


class Field:
    """Rules for one field of a request body.

    ``validator`` is a function that receives the value and returns an error
    message, or None if the value is acceptable.
    """

    def __init__(
        self,
        type: type = str,
        *,
        required: bool = True,
        nullable: bool = False,
        min_length: Optional[int] = None,
        max_length: Optional[int] = None,
        min_value: Optional[float] = None,
        max_value: Optional[float] = None,
        choices: Optional[Iterable[Any]] = None,
        pattern: Optional[str] = None,
        email: bool = False,
        validator: Optional[Callable[[Any], Optional[str]]] = None,
    ) -> None:
        self.type = type
        self.required = required
        self.nullable = nullable
        self.min_length = min_length
        self.max_length = max_length
        self.min_value = min_value
        self.max_value = max_value
        self.choices = None if choices is None else list(choices)
        self.pattern = None if pattern is None else re.compile(pattern)
        self.email = email
        self.validator = validator

    def _type_matches(self, value: Any) -> bool:
        # bool is a subclass of int, but true is not a valid number in an API.
        if isinstance(value, bool) and self.type in (int, float):
            return False
        if self.type is float:
            return isinstance(value, (int, float))
        return isinstance(value, self.type)

    def check(self, value: Any) -> Optional[str]:
        """Return an error message for ``value``, or None if it is valid."""
        if value is None:
            return None if self.nullable else "must not be null"
        if not self._type_matches(value):
            return f"must be of type {self.type.__name__}"
        if isinstance(value, float) and not math.isfinite(value):
            return "must be a finite number"
        if self.min_length is not None and len(value) < self.min_length:
            return f"must have a length of at least {self.min_length}"
        # Length is checked before the pattern so oversized input never reaches it.
        if self.max_length is not None and len(value) > self.max_length:
            return f"must have a length of at most {self.max_length}"
        if self.min_value is not None and value < self.min_value:
            return f"must be at least {self.min_value}"
        if self.max_value is not None and value > self.max_value:
            return f"must be at most {self.max_value}"
        if self.choices is not None and value not in self.choices:
            return f"must be one of {self.choices}"
        if self.pattern is not None and not self.pattern.fullmatch(value):
            return "has an invalid format"
        if self.email and not is_email(value):
            return "must be a valid email address"
        if self.validator is not None:
            return self.validator(value)
        return None


class RequestValidator:
    """Validate a request body against ``{field_name: Field(...)}``.

    Fields that are not in the schema are dropped. With ``strict=True`` they
    are reported as errors instead.
    """

    def __init__(self, schema: Mapping[str, Field], strict: bool = False) -> None:
        self.schema = dict(schema)
        self.strict = strict

    def validate(self, data: Any) -> Dict[str, Any]:
        """Return the validated fields, or raise ``ValidationError``.

        The error's ``details`` maps each failing field to a message.
        """
        if not isinstance(data, Mapping):
            raise ValidationError("Request body must be a JSON object")

        cleaned: Dict[str, Any] = {}
        errors: Dict[str, str] = {}

        for name, field in self.schema.items():
            if name not in data:
                if field.required:
                    errors[name] = "is required"
                continue
            message = field.check(data[name])
            if message:
                errors[name] = message
            else:
                cleaned[name] = data[name]

        if self.strict:
            for name in data:
                if name not in self.schema:
                    errors[name] = "is not an allowed field"

        if errors:
            raise ValidationError(details=errors)
        return cleaned


def require_fields(data: Any, fields: Iterable[str]) -> None:
    """Raise ``ValidationError`` if any of ``fields`` is missing, null or blank."""
    if not isinstance(data, Mapping):
        raise ValidationError("Request body must be a JSON object")

    errors = {}
    for name in fields:
        value = data.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            errors[name] = "is required"
    if errors:
        raise ValidationError(details=errors)
