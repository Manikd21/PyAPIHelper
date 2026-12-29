import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from pyapihelper import (
    APIError,
    Field,
    RequestValidator,
    ResponseBuilder,
    ValidationError,
    from_json,
    handle_error,
    paginate,
)

validator = RequestValidator({"user": Field(dict, schema={"name": Field(str)})})


def reply(error):
    body, status = handle_error(error)
    return JSONResponse(body, status_code=status)


@pytest.fixture
def client():
    app = FastAPI()

    @app.exception_handler(APIError)
    async def on_api_error(request, error):
        return reply(error)

    @app.exception_handler(RequestValidationError)
    async def on_parameter_error(request, error):
        details = {".".join(map(str, e["loc"])): e["msg"] for e in error.errors()}
        return reply(ValidationError(details=details))

    @app.exception_handler(HTTPException)
    async def on_http_error(request, error):
        return reply(APIError(error.detail, status_code=error.status_code,
                              error_code="HTTP_ERROR"))

    @app.exception_handler(Exception)
    async def on_unexpected_error(request, error):
        return reply(error)

    @app.post("/users", status_code=201)
    async def create_user(request: Request):
        data = validator.validate(from_json(await request.body()))
        return ResponseBuilder.created(data)

    @app.get("/users")
    def list_users(page: str = "1"):
        return paginate([1, 2, 3], page, 2)

    @app.get("/users/{user_id}")
    def get_user(user_id: int):
        return ResponseBuilder.success({"id": user_id})

    @app.get("/crash")
    def crash():
        raise RuntimeError("password=hunter2")

    return TestClient(app, raise_server_exceptions=False)


def test_create(client):
    response = client.post("/users", json={"user": {"name": "Asha"}})
    assert response.status_code == 201
    assert response.json()["data"] == {"user": {"name": "Asha"}}


@pytest.mark.parametrize("body, status", [("{bad", 400), ('{"user": {}}', 422)])
def test_bad_request(client, body, status):
    response = client.post("/users", content=body)
    assert response.status_code == status
    assert response.json()["success"] is False


def test_pagination(client):
    assert client.get("/users?page=2").json()["data"] == [3]
    assert client.get("/users?page=x").status_code == 422


@pytest.mark.parametrize("url, status", [("/nope", 404), ("/users/abc", 422)])
def test_framework_errors_use_the_same_format(client, url, status):
    response = client.get(url)
    assert response.status_code == status
    assert response.json()["success"] is False


def test_unexpected_error_is_a_safe_500(client):
    response = client.get("/crash")
    assert response.status_code == 500
    assert "hunter2" not in response.text
