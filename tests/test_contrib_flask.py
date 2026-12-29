import logging
import subprocess
import sys

import pytest
from flask import Flask, abort

from pyapihelper import (
    APIDocs,
    APILogger,
    Field,
    RequestValidator,
    ResponseBuilder,
    get_request_id,
)
from pyapihelper.contrib.flask import init_app, json_response, validate_body, validate_query

validator = RequestValidator({"name": Field(str)})


@pytest.fixture
def client():
    app = Flask(__name__)
    init_app(app, logger=APILogger("t.flask"), docs=APIDocs("Flask API"))

    @app.post("/users")
    @validate_body(validator)
    def create(data):
        return json_response(ResponseBuilder.created(data))

    @app.get("/crash")
    def crash():
        raise RuntimeError("password=hunter2")

    @app.get("/private")
    def private():
        abort(403)

    @app.get("/folder/")
    def folder():
        return "ok"

    return app.test_client()


def test_create_and_invalid_body(client):
    assert client.post("/users", json={"name": "Asha"}).status_code == 201
    assert client.post("/users", data="{bad").status_code == 400
    assert client.post("/users", json={}).get_json()["error"]["details"] == {
        "name": "is required"
    }


@pytest.mark.parametrize("url, status", [("/nope", 404), ("/users", 405), ("/private", 403)])
def test_http_errors(client, url, status):
    response = client.get(url)
    assert response.status_code == status
    assert response.get_json()["success"] is False
    if status == 405:
        assert "POST" in response.headers["Allow"]


def test_redirects_still_work(client):
    assert client.get("/folder").status_code == 308


def test_crash_is_safe_and_logged(client, caplog):
    with caplog.at_level(logging.INFO):
        response = client.get("/crash")
    assert response.status_code == 500
    assert "hunter2" not in response.get_data(as_text=True) + caplog.text
    assert "RuntimeError" in caplog.text
    assert "GET /crash -> 500" in caplog.text


def test_docs_routes(client):
    assert client.get("/openapi.json").get_json()["info"]["title"] == "Flask API"
    assert b"swagger-ui" in client.get("/docs").data


def test_core_does_not_import_any_framework():
    code = (
        "import sys, pyapihelper, pyapihelper.contrib;"
        "print([m for m in ('flask', 'django', 'fastapi') if m in sys.modules])"
    )
    assert subprocess.check_output([sys.executable, "-c", code], text=True) == "[]\n"


def test_query_and_request_id(caplog):
    app = Flask(__name__)
    init_app(app, logger=APILogger("t.flask.query"))
    query = RequestValidator({"n": Field(int), "tag": Field(list, default=list)})

    @app.get("/q")
    @validate_query(query)
    def view(query):
        return json_response(ResponseBuilder.success(query))

    client = app.test_client()
    with caplog.at_level(logging.INFO):
        response = client.get("/q?n=2&tag=a&tag=b", headers={"X-Request-ID": "abc"})
    assert response.get_json()["data"] == {"n": 2, "tag": ["a", "b"]}
    assert response.headers["X-Request-ID"] == "abc"
    assert caplog.records[-1].request_id == "abc"
    assert get_request_id() is None
