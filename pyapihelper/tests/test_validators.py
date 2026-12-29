import pytest

from pyapihelper import Field, RequestValidator, ValidationError, require_fields

validator = RequestValidator(
    {
        "name": Field(str, min_length=2, max_length=20),
        "email": Field(str, email=True),
        "age": Field(int, required=False, min_value=18),
        "score": Field(float, required=False, max_value=100),
    }
)


def errors_for(data, using=validator):
    with pytest.raises(ValidationError) as info:
        using.validate(data)
    return info.value.details


def test_valid_data_drops_unknown_fields():
    data = {"name": "Asha", "email": "asha@example.com", "is_admin": True}
    assert validator.validate(data) == {"name": "Asha", "email": "asha@example.com"}


def test_all_errors_are_reported_together():
    errors = errors_for({"name": "A", "age": 12})
    assert set(errors) == {"name", "email", "age"}


@pytest.mark.parametrize("age", [True, "30", None, 30.5])
def test_wrong_types_are_rejected(age):
    errors = errors_for({"name": "Asha", "email": "a@b.co", "age": age})
    assert "age" in errors


def test_nan_cannot_bypass_limits():
    errors = errors_for({"name": "Asha", "email": "a@b.co", "score": float("nan")})
    assert "score" in errors


def test_strict_mode_rejects_unknown_fields():
    strict = RequestValidator({"name": Field()}, strict=True)
    assert "extra" in errors_for({"name": "x", "extra": 1}, strict)


def test_body_must_be_an_object():
    with pytest.raises(ValidationError):
        validator.validate(["not", "an", "object"])


def test_require_fields_rejects_blank_strings():
    with pytest.raises(ValidationError) as info:
        require_fields({"a": "  ", "b": 0}, ["a", "b"])
    assert set(info.value.details) == {"a"}


def test_very_long_email_is_rejected_quickly():
    errors = errors_for({"name": "Asha", "email": "a@" + "." * 100_000 + "@"})
    assert "email" in errors
