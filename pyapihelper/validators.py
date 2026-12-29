"""Validate incoming request data against a simple schema."""

import copy
import math
import re
from datetime import date, datetime
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Set
from uuid import UUID

from .exceptions import ValidationError

_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_INT_RE = re.compile(r"[+-]?[0-9]{1,18}")
# Explicit shapes, so every Python version accepts the same input.
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DATETIME_RE = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2})?)"
    r"(?:\.([0-9]{1,6}))?(Z|[+-][0-9]{2}:[0-9]{2})?"
)
_BOOLEANS = {"true": True, "1": True, "false": False, "0": False}
_TYPE_NAMES = {date: "date (YYYY-MM-DD)", datetime: "ISO 8601 datetime", UUID: "UUID"}
# Stops a huge invalid list from producing an equally huge error response.
_MAX_ERRORS = 100
_MISSING: Any = object()

Rule = Callable[[Dict[str, Any]], Optional[Mapping[str, str]]]


def is_email(value: Any) -> bool:
    """Basic shape check. It does not prove that the address exists."""
    # The length limit comes first: the pattern is slow on very long input.
    return (
        isinstance(value, str)
        and len(value) <= 254
        and _EMAIL_RE.fullmatch(value) is not None
    )


def _parse(kind: type, text: str) -> Any:
    """Parse a date, datetime or UUID string. Raises ``ValueError``."""
    if kind is UUID:
        return UUID(text)
    if kind is date and _DATE_RE.fullmatch(text):
        return date.fromisoformat(text)
    if kind is datetime:
        match = _DATETIME_RE.fullmatch(text)
        if match:
            base, fraction, zone = match.groups()
            if fraction:
                base += "." + fraction.ljust(6, "0")
            if zone:
                base += "+00:00" if zone == "Z" else zone
            return datetime.fromisoformat(base)
    raise ValueError(text)


class Field:
    """Rules for one field of a request body or query string.

    ``type`` may be ``str``, ``int``, ``float``, ``bool``, ``list``, ``dict``,
    ``date``, ``datetime`` or ``UUID``. The last three are parsed from strings.

    ``validator`` is a function that receives the value and returns an error
    message, or None if the value is acceptable. ``default`` is used when the
    field is absent; it may be a function that returns the value.

    For a nested object use ``Field(dict, schema={...})``. For a list use
    ``Field(list, items=Field(...))``.
    """

    def __init__(
        self,
        type: type = str,
        *,
        required: bool = True,
        nullable: bool = False,
        default: Any = _MISSING,
        strip: bool = False,
        min_length: Optional[int] = None,
        max_length: Optional[int] = None,
        min_value: Any = None,
        max_value: Any = None,
        choices: Optional[Iterable[Any]] = None,
        pattern: Optional[str] = None,
        email: bool = False,
        validator: Optional[Callable[[Any], Optional[str]]] = None,
        schema: Optional[Mapping[str, "Field"]] = None,
        items: Optional["Field"] = None,
    ) -> None:
        if schema is not None and type is not dict:
            raise ValueError("schema can only be used with Field(dict)")
        if items is not None and type is not list:
            raise ValueError("items can only be used with Field(list)")
        self.schema = None if schema is None else dict(schema)
        self.items = items
        self.type = type
        self.default = default
        self.required = required and default is _MISSING
        self.nullable = nullable
        self.strip = strip
        self.min_length = min_length
        self.max_length = max_length
        self.min_value = min_value
        self.max_value = max_value
        self.choices = None if choices is None else list(choices)
        self.pattern = None if pattern is None else re.compile(pattern)
        self.email = email
        self.validator = validator

    @property
    def has_default(self) -> bool:
        return self.default is not _MISSING

    def _default_value(self) -> Any:
        if callable(self.default):
            return self.default()
        return copy.deepcopy(self.default)

    def _convert(self, value: Any, coerce: bool) -> Any:
        """Turn input into the field's type where that is safe, else leave it."""
        if coerce and self.type is list and not isinstance(value, list):
            return [value]
        if not isinstance(value, str):
            return value
        if self.strip:
            value = value.strip()
        try:
            if self.type in _TYPE_NAMES:
                return _parse(self.type, value)
            if coerce:
                if self.type is int and _INT_RE.fullmatch(value):
                    return int(value)
                if self.type is float:
                    return float(value)
                if self.type is bool:
                    return _BOOLEANS.get(value.lower(), value)
        except ValueError:
            pass
        return value

    def _type_matches(self, value: Any) -> bool:
        # bool is a subclass of int, but true is not a valid number in an API.
        if isinstance(value, bool) and self.type in (int, float):
            return False
        if self.type is float:
            return isinstance(value, (int, float))
        # datetime is a subclass of date, but has a time that would be lost.
        if self.type is date and isinstance(value, datetime):
            return False
        return isinstance(value, self.type)

    def _check_rules(self, value: Any) -> Optional[str]:
        """Check this value itself, not what is inside it."""
        if value is None:
            return None if self.nullable else "must not be null"
        if not self._type_matches(value):
            return f"must be a valid {_TYPE_NAMES[self.type]}" if (
                self.type in _TYPE_NAMES
            ) else f"must be of type {self.type.__name__}"
        if isinstance(value, float) and not math.isfinite(value):
            return "must be a finite number"
        if self.min_length is not None and len(value) < self.min_length:
            return f"must have a length of at least {self.min_length}"
        # Length is checked before the pattern so oversized input never reaches it.
        if self.max_length is not None and len(value) > self.max_length:
            return f"must have a length of at most {self.max_length}"
        try:
            if self.min_value is not None and value < self.min_value:
                return f"must be at least {self.min_value}"
            if self.max_value is not None and value > self.max_value:
                return f"must be at most {self.max_value}"
        except TypeError:  # a datetime with a time zone against one without
            return "cannot be compared with the allowed range (check the time zone)"
        if self.choices is not None and value not in self.choices:
            return f"must be one of {[str(c) for c in self.choices]}"
        if self.pattern is not None and not self.pattern.fullmatch(value):
            return "has an invalid format"
        if self.email and not is_email(value):
            return "must be a valid email address"
        return None

    def _validate(
        self,
        value: Any,
        path: str,
        errors: Dict[str, str],
        strict: bool,
        coerce: bool,
    ) -> Any:
        """Return the cleaned value and add any problems to ``errors``."""
        if value is not None:
            value = self._convert(value, coerce)
        message = self._check_rules(value)
        if message:
            errors[path] = message
            return value
        if value is None:
            return value

        errors_before = len(errors)
        if self.schema is not None:
            value = _validate_object(
                self.schema, value, f"{path}.", errors, strict, coerce
            )
        elif self.items is not None:
            cleaned: List[Any] = []
            for index, item in enumerate(value):
                if len(errors) >= _MAX_ERRORS:
                    break
                cleaned.append(
                    self.items._validate(
                        item, f"{path}[{index}]", errors, strict, coerce
                    )
                )
            value = cleaned

        # A custom validator only sees values whose contents are already valid.
        if self.validator is not None and len(errors) == errors_before:
            message = self.validator(value)
            if message:
                errors[path] = message
        return value

    def check(self, value: Any) -> Optional[str]:
        """Return the first error message for ``value``, or None if it is valid."""
        errors: Dict[str, str] = {}
        self._validate(value, "", errors, False, False)
        for path, message in errors.items():
            return f"{path.lstrip('.')}: {message}" if path else message
        return None


def _validate_object(
    schema: Mapping[str, Field],
    data: Mapping[str, Any],
    prefix: str,
    errors: Dict[str, str],
    strict: bool,
    coerce: bool,
) -> Dict[str, Any]:
    cleaned: Dict[str, Any] = {}
    for name, field in schema.items():
        if len(errors) >= _MAX_ERRORS:
            return cleaned
        if name in data:
            cleaned[name] = field._validate(
                data[name], prefix + name, errors, strict, coerce
            )
        elif field.has_default:
            cleaned[name] = field._default_value()
        elif field.required:
            errors[prefix + name] = "is required"

    if strict:
        for name in data:
            if len(errors) >= _MAX_ERRORS:
                break
            if name not in schema:
                errors[f"{prefix}{name}"] = "is not an allowed field"
    return cleaned


class RequestValidator:
    """Validate a request body against ``{field_name: Field(...)}``.

    Fields that are not in the schema are dropped. With ``strict=True`` they
    are reported as errors instead. ``rules`` are functions that compare
    fields: each receives the cleaned data and returns ``{field: message}`` or
    None. They run only when every field is valid, and must allow for optional
    fields being absent.
    """

    def __init__(
        self,
        schema: Mapping[str, Field],
        strict: bool = False,
        rules: Iterable[Rule] = (),
    ) -> None:
        self.schema = dict(schema)
        self.strict = strict
        self.rules = list(rules)

    def validate(self, data: Any, coerce: bool = False) -> Dict[str, Any]:
        """Return the validated fields, or raise ``ValidationError``.

        Use ``coerce=True`` for query strings and forms, where numbers and
        booleans arrive as text. The error's ``details`` maps each failing
        field to a message, such as ``address.city`` or ``items[0].price``.
        """
        if not isinstance(data, Mapping):
            raise ValidationError("Request body must be a JSON object")

        errors: Dict[str, str] = {}
        cleaned = _validate_object(
            self.schema, data, "", errors, self.strict, coerce
        )
        if not errors:
            for rule in self.rules:
                errors.update(rule(cleaned) or {})
        if errors:
            raise ValidationError(details=errors)
        return cleaned


def validate_model(model: Any, data: Any) -> Any:
    """Validate ``data`` with a Pydantic (v2) model and return the instance.

    Failures raise this library's ``ValidationError``, so responses keep the
    standard format. Pydantic is not a dependency; install it yourself.
    """
    validate = getattr(model, "model_validate", None)
    if validate is None:
        raise TypeError("validate_model() needs a Pydantic v2 model class")
    try:
        return validate(data)
    except ValueError as error:  # Pydantic's ValidationError is a ValueError
        problems = getattr(error, "errors", None)
        if problems is None:
            raise
        details: Dict[str, str] = {}
        for problem in problems()[:_MAX_ERRORS]:
            path = ""
            for part in problem["loc"]:
                if isinstance(part, int):
                    path += f"[{part}]"
                else:
                    path += f".{part}" if path else str(part)
            details[path or "body"] = problem["msg"]
        raise ValidationError(details=details) from error


def check_validator(validator: Any) -> None:
    """Raise ``TypeError`` unless this is a validator or a Pydantic v2 model."""
    if not isinstance(validator, RequestValidator) and not hasattr(
        validator, "model_validate"
    ):
        raise TypeError("expected a RequestValidator or a Pydantic v2 model class")


def validate_with(validator: Any, data: Any, coerce: bool = False) -> Any:
    """Validate with a ``RequestValidator`` (returns a dict) or a Pydantic model
    (returns an instance). Pydantic converts text by its own rules.
    """
    if isinstance(validator, RequestValidator):
        return validator.validate(data, coerce=coerce)
    return validate_model(validator, data)


def list_fields(validator: Any) -> Set[str]:
    """Names that take several values, as in ``?tag=a&tag=b``."""
    if isinstance(validator, RequestValidator):
        return {n for n, f in validator.schema.items() if f.type is list}
    properties = validator.model_json_schema().get("properties", {})
    return {
        name
        for name, schema in properties.items()
        if any(s.get("type") == "array" for s in schema.get("anyOf", [schema]))
    }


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
