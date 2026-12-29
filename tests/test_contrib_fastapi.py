import logging
from datetime import date

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from pyapihelper import APILogger, Field, RequestValidator, ResponseBuilder
from pyapihelper.contrib.fastapi import init_app, json_response, validate_body, validate_query

validator = RequestValidator({"name": Field(str)})


@pytest.fixture
def client():
    app = FastAPI()
    init_app(app, logger=APILogger("t.fastapi"))

    @app.post("/users", status_code=201)
    def create(data: dict = Depends(validate_body(validator))):
        return ResponseBuilder.created(data)

    @app.get("/items/{item_id}")
    def item(item_id: int):
        return json_response(ResponseBuilder.success({"on": date(2026, 1, 1)}))

    @app.get("/private")
    def private():
        raise HTTPException(401, {"reason": "no token"}, {"WWW-Authenticate": "Bearer"})

    @app.get("/crash")
    def crash():
        raise RuntimeError("password=hunter2")

    return TestClient(app, raise_server_exceptions=False)


def test_create_and_invalid_body(client):
    assert client.post("/users", json={"name": "Asha"}).status_code == 201
    assert client.post("/users", content="{bad").status_code == 400
    assert client.post("/users", json={}).status_code == 422


def test_json_response_encodes_dates(client):
    assert client.get("/items/1").json()["data"] == {"on": "2026-01-01"}


@pytest.mark.parametrize(
    "url, status", [("/nope", 404), ("/users", 405), ("/items/x", 422), ("/private", 401)]
)
def test_framework_errors(client, url, status):
    response = client.get(url)
    assert response.status_code == status
    assert response.json()["success"] is False
    if status == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.json()["error"]["details"] == {"reason": "no token"}


def test_crash_is_safe_and_logged(client, caplog):
    with caplog.at_level(logging.INFO):
        response = client.get("/crash")
    assert response.status_code == 500
    assert "hunter2" not in response.text
    assert "GET /crash -> 500" in caplog.text


def test_query_and_request_id(caplog):
    app = FastAPI()
    init_app(app, logger=APILogger("t.fastapi.query"))
    query = RequestValidator({"n": Field(int), "tag": Field(list, default=list)})

    @app.get("/q")
    def view(data: dict = Depends(validate_query(query))):
        return ResponseBuilder.success(data)

    @app.get("/boom")
    def boom():
        raise RuntimeError("x")

    client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.INFO):
        response = client.get("/q?n=2&tag=a&tag=b", headers={"X-Request-ID": "abc"})
        assert response.json()["data"] == {"n": 2, "tag": ["a", "b"]}
        assert response.headers["X-Request-ID"] == "abc"
        failed = client.get("/boom", headers={"X-Request-ID": "def"})
    assert failed.headers["X-Request-ID"] == "def"
    ours = [r for r in caplog.records if r.name == "t.fastapi.query"]
    assert {r.request_id for r in ours if "/boom" in r.getMessage()} == {"def"}
    assert [r.request_id for r in ours if "RuntimeError" in r.getMessage()] == ["def"]
