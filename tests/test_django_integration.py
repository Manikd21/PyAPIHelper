from datetime import date
from functools import wraps

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, JsonResponse
from django.test import Client, override_settings
from django.urls import path
from django.views.decorators.csrf import csrf_exempt

from pyapihelper import (
    APIDocs,
    Field,
    RequestValidator,
    ResponseBuilder,
    from_json,
    handle_error,
    paginate,
)

validator = RequestValidator({"user": Field(dict, schema={"name": Field(str)})})
docs = APIDocs("Django API")
docs.add("post", "/users", request=validator, status_code=201)


def api_view(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except (Http404, PermissionDenied):  # Django answers these itself
            raise
        except Exception as error:
            body, status = handle_error(error)
            return JsonResponse(body, status=status)

    return csrf_exempt(wrapper)


@api_view
def users(request):
    if request.method == "POST":
        data = validator.validate(from_json(request.body))
        return JsonResponse(ResponseBuilder.created(data), status=201)
    return JsonResponse(paginate([date(2026, 1, 1)] * 3, request.GET.get("page", 1), 2))


@api_view
def crash(request):
    raise RuntimeError("password=hunter2")


@api_view
def missing(request):
    raise Http404


urlpatterns = (
    path("users", users),
    path("crash", crash),
    path("missing", missing),
    path("openapi.json", lambda request: JsonResponse(docs.to_dict())),
    path("docs", lambda request: HttpResponse(docs.swagger_ui_html())),
)

@pytest.fixture
def client():
    with override_settings(ROOT_URLCONF=urlpatterns):
        yield Client(enforce_csrf_checks=True)


def post(client, body):
    return client.post("/users", data=body, content_type="application/json")


def test_create(client):
    response = post(client, '{"user": {"name": "Asha"}}')
    assert response.status_code == 201
    assert response.json()["data"] == {"user": {"name": "Asha"}}


@pytest.mark.parametrize("body, status", [("{bad", 400), ('{"user": {}}', 422)])
def test_bad_request(client, body, status):
    response = post(client, body)
    assert response.status_code == status
    assert response.json()["success"] is False


def test_pagination_from_query_string(client):
    result = client.get("/users?page=2").json()
    assert result["data"] == ["2026-01-01"]
    assert client.get("/users?page=x").status_code == 422


def test_unexpected_error_is_a_safe_500(client):
    response = client.get("/crash")
    assert response.status_code == 500
    assert b"hunter2" not in response.content


def test_django_404_is_kept(client):
    assert client.get("/missing").status_code == 404


def test_docs_are_served(client):
    assert client.get("/openapi.json").json()["info"]["title"] == "Django API"
    assert b"swagger-ui" in client.get("/docs").content
