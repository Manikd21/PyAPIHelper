import pytest
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import Client, override_settings
from django.urls import include, path
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from pyapihelper import APIDocs, Field, RequestValidator, ResponseBuilder, get_request_id
from pyapihelper.contrib.django import docs_urls, json_response, validate_body, validate_query

validator = RequestValidator({"name": Field(str)})


@csrf_exempt
@require_POST
@validate_body(validator)
def create(request, data):
    return json_response(ResponseBuilder.created(data))


@validate_body(validator)
def protected(request, data):
    return json_response(ResponseBuilder.success(data))


def crash(request):
    raise RuntimeError("password=hunter2")


def private(request):
    raise PermissionDenied


urlpatterns = (
    path("api/users", create),
    path("api/protected", protected),
    path("api/crash", crash),
    path("api/private", private),
    path("api/", include(docs_urls(APIDocs("Django API")))),
    path("page", lambda request: HttpResponse("missing", status=404)),
)


@pytest.fixture
def client():
    with override_settings(
        ROOT_URLCONF=urlpatterns,
        MIDDLEWARE=[
            "pyapihelper.contrib.django.PyAPIHelperMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
        ],
    ):
        yield Client(enforce_csrf_checks=True, raise_request_exception=False)


def post(client, url, body):
    return client.post(url, data=body, content_type="application/json")


def test_create_and_invalid_body(client):
    assert post(client, "/api/users", '{"name": "Asha"}').status_code == 201
    assert post(client, "/api/users", "{bad").status_code == 400
    assert post(client, "/api/users", "{}").status_code == 422


@pytest.mark.parametrize(
    "url, status", [("/api/nope", 404), ("/api/users", 405), ("/api/private", 403)]
)
def test_django_errors(client, url, status):
    response = client.get(url)
    assert response.status_code == status
    assert response.json()["success"] is False
    if status == 405:
        assert response["Allow"] == "POST"


def test_csrf_protection_stays_on(client):
    response = post(client, "/api/protected", '{"name": "Asha"}')
    assert response.status_code == 403
    assert response.json()["success"] is False


def test_crash_is_safe_and_logged(client, caplog):
    response = client.get("/api/crash")
    assert response.status_code == 500
    assert b"hunter2" not in response.content
    assert "RuntimeError" in caplog.text


def test_pages_outside_the_prefix_are_untouched(client):
    assert client.get("/page").content == b"missing"


def test_docs_urls(client):
    assert client.get("/api/openapi.json").json()["info"]["title"] == "Django API"
    assert b"/api/openapi.json" in client.get("/api/docs").content


def test_query_and_request_id(client):
    query = RequestValidator({"n": Field(int), "tag": Field(list, default=list)})
    view = validate_query(query)(
        lambda request, query: json_response(ResponseBuilder.success(query))
    )
    with override_settings(ROOT_URLCONF=(path("api/q", view),)):
        response = client.get("/api/q?n=2&tag=a&tag=b", HTTP_X_REQUEST_ID="abc")
    assert response.json()["data"] == {"n": 2, "tag": ["a", "b"]}
    assert response["X-Request-ID"] == "abc"
    assert get_request_id() is None
