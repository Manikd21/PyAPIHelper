from openapi_spec_validator import validate

from pyapihelper import APIDocs, Field, RequestValidator

validator = RequestValidator(
    {
        "name": Field(str, min_length=2, pattern="[a-z]+"),
        "role": Field(str, required=False, nullable=True, choices=["admin", "user"]),
        "items": Field(list, items=Field(dict, schema={"price": Field(float, min_value=0)})),
    },
    strict=True,
)


def make_docs(title="Shop API"):
    docs = APIDocs(title, "1.0.0", "Demo")
    docs.add("post", "/users", request=validator, status_code=201)
    docs.add("get", "/users", paginated=True)
    docs.add("get", "/users/<int:user_id>", errors=[404])
    return docs


def test_document_is_valid_openapi():
    validate(make_docs().to_dict())


def test_request_body_follows_the_validator():
    post = make_docs().to_dict()["paths"]["/users"]["post"]
    schema = post["requestBody"]["content"]["application/json"]["schema"]
    assert schema["required"] == ["name", "items"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["name"]["pattern"] == "^(?:[a-z]+)$"
    price = schema["properties"]["items"]["items"]["properties"]["price"]
    assert price == {"type": "number", "minimum": 0}
    assert set(post["responses"]) == {"201", "422", "500"}


def test_path_parameters():
    get = make_docs().to_dict()["paths"]["/users/{user_id}"]["get"]
    assert get["parameters"][0]["schema"] == {"type": "integer"}
    assert "404" in get["responses"]


def test_html_escapes_title_and_url():
    page = make_docs("<script>x</script>").swagger_ui_html("</script><b>")
    assert "<script>x" not in page
    assert "</script><b>" not in page
