import json
import logging
from datetime import date, datetime, timezone
from uuid import UUID

import pytest
from openapi_spec_validator import validate

from pyapihelper import (
    APIDocs,
    APILogger,
    Field,
    RequestValidator,
    ValidationError,
    cursor_paginate,
    decode_cursor,
    encode_cursor,
    paginate,
    paginate_query,
    parse_sort,
    redact,
    reset_request_id,
    set_request_id,
)


def errors_for(validator, data, **kwargs):
    with pytest.raises(ValidationError) as info:
        validator.validate(data, **kwargs)
    return info.value.details


typed = RequestValidator(
    {
        "day": Field(date),
        "at": Field(datetime, required=False),
        "id": Field(UUID, required=False),
    }
)


def test_dates_and_uuids_are_parsed():
    result = typed.validate(
        {"day": "2026-01-02", "at": "2026-01-02T10:30:00.5Z",
         "id": "12345678-1234-5678-1234-567812345678"}
    )
    assert result["day"] == date(2026, 1, 2)
    assert result["at"] == datetime(2026, 1, 2, 10, 30, 0, 500000, timezone.utc)
    assert isinstance(result["id"], UUID)


@pytest.mark.parametrize(
    "data", [{"day": "20260102"}, {"day": "2026-02-30"}, {"day": 5},
             {"day": "2026-01-02", "at": "tomorrow"}, {"day": "2026-01-02", "id": "x"}]
)
def test_bad_dates_and_uuids(data):
    assert errors_for(typed, data)


def test_time_zone_mismatch_is_an_error_not_a_crash():
    field = Field(datetime, min_value=datetime(2026, 1, 1))
    assert "time zone" in field.check("2027-01-01T00:00:00Z")


query = RequestValidator(
    {
        "limit": Field(int, default=10, max_value=50),
        "active": Field(bool, required=False),
        "tag": Field(list, default=list, items=Field(str)),
        "q": Field(str, required=False, strip=True, min_length=2),
    }
)


def test_coercion_and_defaults():
    assert query.validate({"active": "FALSE", "tag": "a", "q": " hi "}, coerce=True) == {
        "limit": 10, "active": False, "tag": ["a"], "q": "hi"
    }
    assert query.validate({})["tag"] is not query.validate({})["tag"]


@pytest.mark.parametrize(
    "data", [{"limit": "51"}, {"limit": "1.5"}, {"limit": "9" * 5000},
             {"active": "yes"}, {"q": "  a  "}]
)
def test_coercion_failures(data):
    assert set(errors_for(query, data, coerce=True)) == set(data)


def test_text_is_not_coerced_in_json_bodies():
    assert errors_for(query, {"limit": "5"}) == {"limit": "must be of type int"}


def test_rules_compare_fields():
    validator = RequestValidator(
        {"a": Field(int), "b": Field(int)},
        rules=[lambda d: {"b": "too small"} if d["b"] < d["a"] else None],
    )
    assert errors_for(validator, {"a": 2, "b": 1}) == {"b": "too small"}
    assert set(errors_for(validator, {"a": "x", "b": 1})) == {"a"}


def test_links_keep_other_parameters():
    links = paginate(list(range(30)), page=2, url="/users?role=admin&page=2")["meta"]["links"]
    assert links["next"] == "/users?role=admin&page=3&per_page=10"
    assert links["prev"] == "/users?role=admin&page=1&per_page=10"
    assert paginate([], url="/u")["meta"]["links"]["next"] is None


def test_paginate_query_does_not_fetch_past_the_end():
    calls = []
    fetch = lambda offset, limit: calls.append((offset, limit)) or [1]
    assert paginate_query(25, fetch, page=3)["data"] == [1]
    assert paginate_query(25, fetch, page=10**30)["data"] == []
    assert calls == [(20, 10)]


def test_cursor_round_trip():
    result = cursor_paginate([{"id": 1}, {"id": 2}, {"id": 3}], 2, lambda r: r["id"], "s")
    assert result["data"] == [{"id": 1}, {"id": 2}]
    assert decode_cursor(result["meta"]["next_cursor"], "s") == 2
    assert cursor_paginate([], 2, lambda r: r, "s")["meta"]["next_cursor"] is None


@pytest.mark.parametrize("cursor", ["", "abc", "Mg==.\u00e9", encode_cursor(2, "other")])
def test_tampered_cursor(cursor):
    with pytest.raises(ValidationError):
        decode_cursor(cursor, "s")


def test_cursor_needs_a_secret():
    with pytest.raises(ValueError):
        encode_cursor(1, "")


def test_parse_sort():
    assert parse_sort("-created, name", ["created", "name"]) == [
        ("created", "desc"), ("name", "asc")
    ]
    assert parse_sort(None, []) == []
    with pytest.raises(ValidationError):
        parse_sort("name;drop", ["name"])


def test_redact():
    data = {"user": "a", "Password": "x", "nested": [{"access_token": "y"}], "pin": 1}
    assert redact(data, ["pin"]) == {
        "user": "a", "Password": "***", "nested": [{"access_token": "***"}], "pin": "***"
    }


def test_json_log_with_request_id(tmp_path):
    path = tmp_path / "api.log"
    logger = APILogger("t.json", log_file=str(path), json_format=True, slow_ms=10)
    token = set_request_id("req-1")
    try:
        logger.log_request("GET", "/x", 200, 50, password="hunter2")
    finally:
        reset_request_id(token)
    entry = json.loads(path.read_text())
    assert entry["request_id"] == "req-1"
    assert entry["level"] == "WARNING" and entry["message"].endswith("SLOW")
    assert entry["fields"] == {"password": "***"}


def test_text_log_fields_cannot_forge_lines(tmp_path):
    path = tmp_path / "api.log"
    APILogger("t.text", log_file=str(path)).log_request("GET", "/", 200, note="a\nFAKE")
    assert len(path.read_text().splitlines()) == 1


def test_unsafe_request_id_is_replaced(caplog):
    token = set_request_id("bad\nid")
    try:
        with caplog.at_level(logging.INFO):
            APILogger("t.ids").log_request("GET", "/", 200)
        assert len(caplog.records[0].request_id) == 32
    finally:
        reset_request_id(token)


def test_log_rotation(tmp_path):
    path = tmp_path / "api.log"
    logger = APILogger("t.rotate", log_file=str(path), max_bytes=100, backup_count=1)
    for _ in range(5):
        logger.log_request("GET", "/x", 200)
    assert (tmp_path / "api.log.1").exists()


def test_docs_for_new_types_and_query():
    docs = APIDocs("t")
    docs.add("get", "/r", query=query)
    docs.add("post", "/r", request=typed)
    validate(docs.to_dict())
    paths = docs.to_dict()["paths"]["/r"]
    assert paths["get"]["parameters"][0]["schema"]["default"] == 10
    body = paths["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert body["properties"]["day"] == {"type": "string", "format": "date"}
