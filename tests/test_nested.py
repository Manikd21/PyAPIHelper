import pytest

from pyapihelper import Field, RequestValidator, ValidationError

SCHEMA = {
    "address": Field(dict, schema={"city": Field(str, min_length=2)}),
    "items": Field(
        list,
        min_length=1,
        max_length=500,
        items=Field(dict, schema={"price": Field(float, min_value=0)}),
    ),
    "tags": Field(list, required=False, items=Field(str)),
}
validator = RequestValidator(SCHEMA)


def errors_for(data, using=validator):
    with pytest.raises(ValidationError) as info:
        using.validate(data)
    return info.value.details


def body(**changes):
    return {"address": {"city": "Chennai"}, "items": [{"price": 10}], **changes}


def test_nested_unknown_fields_are_dropped():
    data = body(
        address={"city": "Chennai", "is_admin": True},
        items=[{"price": 10, "free": True}],
    )
    assert validator.validate(data) == body()


def test_error_paths_point_to_the_failing_value():
    errors = errors_for(body(address={}, items=[{"price": 1}, {"price": -1}], tags=["a", 5]))
    assert set(errors) == {"address.city", "items[1].price", "tags[1]"}


@pytest.mark.parametrize("changes", [{"address": "x"}, {"items": {}}, {"items": []}])
def test_wrong_container(changes):
    assert set(errors_for(body(**changes))) == set(changes)


def test_strict_applies_to_nested_objects():
    strict = RequestValidator(SCHEMA, strict=True)
    errors = errors_for(body(address={"city": "Chennai", "x": 1}), strict)
    assert set(errors) == {"address.x"}


def test_number_of_errors_is_limited():
    errors = errors_for(body(tags=[1] * 10_000))
    assert len(errors) == 100


def test_custom_validator_runs_only_on_valid_contents():
    field = Field(list, items=Field(int), validator=lambda v: None if sum(v) < 10 else "too big")
    assert field.check([1, "a"]) == "[1]: must be of type int"
    assert field.check([20]) == "too big"
    assert field.check([1]) is None


@pytest.mark.parametrize("kwargs", [{"schema": {}}, {"items": Field()}])
def test_misuse_is_reported(kwargs):
    with pytest.raises(ValueError):
        Field(str, **kwargs)
