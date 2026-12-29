import logging

import pytest
from django.test import Client, override_settings
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from flask import Flask
from openapi_spec_validator import validate

from pyapihelper import (
    APIDocs,
    APILogger,
    Field,
    RequestValidator,
    ResponseBuilder,
    bind_context,
    reset_context,
)
from pyapihelper.contrib import django as dj
from pyapihelper.contrib import flask as fl


def test_bind_and_context(caplog):
    base = APILogger("t.bind")
    child = base.bind(component="pay").bind(region="in")
    token = bind_context(user_id=1, region="old")
    with caplog.at_level(logging.INFO):
        child.info("captured\nFAKE", amount=5, token="secret")
        base.warning("plain")
    reset_context(token)
    first, second = caplog.records
    assert first.getMessage() == "captured\\nFAKE"
    assert first.fields == {
        "user_id": 1, "region": "in", "component": "pay", "amount": 5, "token": "***"
    }
    assert second.fields == {"user_id": 1, "region": "old"}
    assert second.levelno == logging.WARNING


def test_processors_change_drop_and_survive_errors(caplog):
    def add(fields):
        fields["password"] = "added"
        fields["event"] = fields["event"].upper()
        return fields

    def drop_noise(fields):
        return None if fields["event"] == "NOISE" else fields

    def broken(fields):
        raise KeyError("x")

    logger = APILogger("t.proc", processors=[add, broken, drop_noise])
    with caplog.at_level(logging.INFO):
        logger.info("noise")
        logger.log_request("GET", "/x", 200)
    (record,) = caplog.records
    assert record.getMessage() == "GET /X -> 200"
    assert record.fields == {"password": "***", "processor_error": "KeyError"}


def test_context_does_not_leak_between_requests(caplog):
    app = Flask(__name__)
    fl.init_app(app)
    logger = APILogger("t.leak")

    @app.get("/<name>")
    def view(name):
        if name == "first":
            bind_context(user="asha")
        logger.info(name)
        return "ok"

    with caplog.at_level(logging.INFO):
        app.test_client().get("/first")
        app.test_client().get("/second")
    records = [r for r in caplog.records if r.name == "t.leak"]
    assert [r.fields for r in records] == [{"user": "asha"}, {}]


def test_django_require_methods():
    @csrf_exempt
    @dj.require_methods("put", "patch")
    @dj.validate_body(RequestValidator({"name": Field(str)}))
    def update(request, data):
        return dj.json_response(ResponseBuilder.success(data))

    urls = (path("api/users", update), path("api/", __import__("django").urls.include(
        dj.docs_urls(APIDocs("t")))))
    with override_settings(ROOT_URLCONF=urls, MIDDLEWARE=[]):
        client = Client(enforce_csrf_checks=True)
        ok = client.put("/api/users", '{"name": "a"}', content_type="application/json")
        wrong = client.post("/api/users", "{bad", content_type="application/json")
        spec = client.get("/api/openapi.json").json()
    assert ok.status_code == 200
    assert wrong.status_code == 405
    assert wrong["Allow"] == "PUT, PATCH"
    validate(spec)
    operations = spec["paths"]["/api/users"]
    assert set(operations) == {"put", "patch"}
    assert "requestBody" in operations["patch"]


def test_require_methods_needs_a_method():
    with pytest.raises(ValueError):
        dj.require_methods()
