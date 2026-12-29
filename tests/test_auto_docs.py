import subprocess
import sys
from enum import Enum
from typing import List, Optional

import pytest
from django.http import HttpResponse
from django.test import Client, override_settings
from django.urls import include, path
from django.views import View
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from flask import Flask
from openapi_spec_validator import validate
from pydantic import BaseModel

from pyapihelper import APIDocs, Field, RequestValidator, ResponseBuilder
from pyapihelper.contrib import django as dj
from pyapihelper.contrib import fastapi as fa
from pyapihelper.contrib import flask as fl


class Role(Enum):
    admin = "admin"
    user = "user"


class Address(BaseModel):
    city: str


class User(BaseModel):
    name: str
    nickname: Optional[str] = None
    role: Role = Role.user
    addresses: List[Address] = []


class Search(BaseModel):
    limit: int = 10
    tag: List[str] = []


class Node(BaseModel):
    children: List["Node"] = []


plain = RequestValidator({"title": Field(str, nullable=True)})
BODY = '{"name": "Asha", "addresses": [{"city": "Chennai"}]}'


def body_of(spec, url):
    schema = spec["paths"][url]["post"]["requestBody"]["content"]["application/json"]
    return schema["schema"]


def check(spec):
    validate(spec)
    user = body_of(spec, "/api/users")
    if "$ref" in user:
        user = spec["components"]["schemas"][user["$ref"].rsplit("/", 1)[1]]
    assert user["required"] == ["name"]
    assert "Address" in spec["components"]["schemas"]
    assert "title" in body_of(spec, "/api/notes")["properties"]
    names = {p["name"] for p in spec["paths"]["/api/search"]["get"]["parameters"]}
    assert names == {"limit", "tag"}


def check_requests(post, get):
    assert post("/api/users", BODY)[0] == 201
    status, result = post("/api/users", '{"addresses": [{}]}')
    assert status == 422
    assert set(result["error"]["details"]) == {"name", "addresses[0].city"}
    assert get("/api/search?limit=5&tag=a&tag=b")[1]["data"] == {
        "limit": 5, "tag": ["a", "b"]
    }


def test_flask():
    app = Flask(__name__)
    fl.init_app(app, docs=APIDocs("t"))

    @app.post("/api/users")
    @fl.validate_body(User, status_code=201)
    def create(data):
        """Create a user."""
        return fl.json_response(ResponseBuilder.created(data.name))

    @app.post("/api/notes")
    @fl.validate_body(plain)
    def note(data):
        return "ok"

    @app.get("/api/search")
    @fl.validate_query(Search)
    def search(query):
        return fl.json_response(ResponseBuilder.success(query.model_dump()))

    @app.get("/api/items/<int:item_id>")
    def item(item_id):
        return "ok"

    client = app.test_client()

    def post(url, body):
        response = client.post(url, data=body)
        return response.status_code, response.get_json()

    check_requests(post, lambda url: (200, client.get(url).get_json()))
    spec = client.get("/openapi.json").get_json()
    check(spec)
    assert spec["paths"]["/api/users"]["post"]["summary"] == "Create a user."
    assert "201" in spec["paths"]["/api/users"]["post"]["responses"]
    assert "/api/items/{item_id}" in spec["paths"]
    assert "/openapi.json" not in spec["paths"]


@pytest.mark.parametrize("auto", [True, False])
def test_flask_manual_entry_wins_and_auto_can_be_off(auto):
    docs = APIDocs("t")
    docs.add("get", "/a", summary="by hand")
    app = Flask(__name__)
    fl.init_app(app, docs=docs, auto_docs=auto)
    app.add_url_rule("/a", "a", lambda: "a")
    app.add_url_rule("/b", "b", lambda: "b")
    spec = app.test_client().get("/openapi.json").get_json()
    assert spec["paths"]["/a"]["get"]["summary"] == "by hand"
    assert ("/b" in spec["paths"]) is auto
    assert "/b" not in docs.to_dict()["paths"]


def test_fastapi():
    app = FastAPI()
    fa.init_app(app)
    router = APIRouter(prefix="/api")

    @router.post("/users", status_code=201)
    def create(data: User = Depends(fa.validate_body(User))):
        return ResponseBuilder.created(data.name)

    @router.post("/notes")
    def note(data: dict = Depends(fa.validate_body(plain))):
        return data

    @router.get("/search")
    def search(query: Search = Depends(fa.validate_query(Search))):
        return ResponseBuilder.success(query.model_dump())

    app.include_router(router)
    client = TestClient(app)

    def post(url, body):
        response = client.post(url, content=body)
        return response.status_code, response.json()

    check_requests(post, lambda url: (200, client.get(url).json()))
    spec = client.get("/openapi.json").json()
    check(spec)
    assert client.get("/openapi.json").json() == spec  # nothing added twice


def test_django():
    @dj.validate_body(User, status_code=201)
    def create(request, data):
        return dj.json_response(ResponseBuilder.created(data.name))

    @dj.validate_body(plain)
    def note(request, data):
        return HttpResponse("ok")

    @dj.validate_query(Search)
    def search(request, query):
        return dj.json_response(ResponseBuilder.success(query.model_dump()))

    class Item(View):
        def get(self, request, item_id):
            return HttpResponse("ok")

        def delete(self, request, item_id):
            return HttpResponse("ok")

    urls = (
        path("api/", include([
            path("users", create),
            path("notes", note),
            path("search", search),
            path("items/<int:item_id>", Item.as_view()),
        ])),
        path("api/", include(dj.docs_urls(APIDocs("t")))),
        path("admin-page", lambda request: HttpResponse("x")),
    )
    with override_settings(
        ROOT_URLCONF=urls,
        MIDDLEWARE=["pyapihelper.contrib.django.PyAPIHelperMiddleware"],
    ):
        client = Client()

        def post(url, body):
            response = client.post(url, data=body, content_type="application/json")
            return response.status_code, response.json()

        check_requests(post, lambda url: (200, client.get(url).json()))
        spec = client.get("/api/openapi.json").json()
    check(spec)
    assert set(spec["paths"]) == {
        "/api/users", "/api/notes", "/api/search", "/api/items/{item_id}"
    }
    assert set(spec["paths"]["/api/items/{item_id}"]) == {"get", "delete"}


def test_same_model_name_and_recursive_model():
    def make(kind):
        class Inner(BaseModel):
            value: kind

        class Outer(BaseModel):
            inner: Inner

        return Outer

    docs = APIDocs("t")
    docs.add("post", "/a", request=make(int))
    docs.add("post", "/b", request=make(str))
    docs.add("post", "/c", request=make(str))
    docs.add("post", "/d", request=Node)
    spec = docs.to_dict()
    validate(spec)
    assert {"Inner", "Inner_2", "Node"} <= set(spec["components"]["schemas"])
    assert "Inner_3" not in spec["components"]["schemas"]
    assert body_of(spec, "/b") == body_of(spec, "/c") != body_of(spec, "/a")


@pytest.mark.parametrize("decorator", [fl.validate_body, fa.validate_query, dj.validate_body])
def test_wrong_validator_fails_at_startup(decorator):
    with pytest.raises(TypeError):
        decorator(dict)


def test_adapters_do_not_import_pydantic():
    code = (
        "import sys, pyapihelper, pyapihelper.contrib.flask, pyapihelper.contrib.django;"
        "print('pydantic' in sys.modules)"
    )
    assert subprocess.check_output([sys.executable, "-c", code], text=True) == "False\n"
