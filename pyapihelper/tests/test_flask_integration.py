import pytest
from flask import Flask, request
from werkzeug.exceptions import HTTPException

from pyapihelper import APIError, ResponseBuilder, handle_error, require_fields


@pytest.fixture
def client():
    app = Flask(__name__)

    @app.errorhandler(APIError)
    def on_api_error(error):
        return handle_error(error)

    @app.errorhandler(Exception)
    def on_unexpected_error(error):
        if isinstance(error, HTTPException):
            return handle_error(APIError(error.description, status_code=error.code,
                                         error_code="HTTP_ERROR"))
        return handle_error(error)

    @app.post("/users")
    def create_user():
        data = request.get_json(silent=True)
        require_fields(data, ["name"])
        return ResponseBuilder.created(data), 201

    @app.get("/crash")
    def crash():
        raise RuntimeError("password=hunter2")

    return app.test_client()


def test_success(client):
    response = client.post("/users", json={"name": "Asha"})
    assert response.status_code == 201
    assert response.get_json()["data"] == {"name": "Asha"}


@pytest.mark.parametrize("body", ["{bad", "[1]", '{"name": ""}'])
def test_invalid_body(client, body):
    response = client.post("/users", data=body, content_type="application/json")
    assert response.status_code == 422
    assert response.get_json()["success"] is False


def test_unexpected_error_is_a_safe_500(client):
    response = client.get("/crash")
    assert response.status_code == 500
    assert b"hunter2" not in response.data


@pytest.mark.parametrize("path, status", [("/missing", 404), ("/users", 405)])
def test_framework_errors_keep_their_status(client, path, status):
    response = client.get(path)
    assert response.status_code == status
    assert response.get_json()["status_code"] == status
