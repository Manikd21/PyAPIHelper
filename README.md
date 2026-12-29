# PyAPIHelper

A lightweight Python library for common API tasks. It has no dependencies and
works with Flask, FastAPI, Django or plain Python. Requires Python 3.9+.

## Installation

```bash
pip install git+https://github.com/Manikd21/PyAPIHelper.git
```

## Features

| Feature | Use |
| --- | --- |
| Response Builder | `ResponseBuilder.success()`, `.created()`, `.error()` |
| Error Handler | `handle_error()`, `NotFoundError` and other exceptions |
| Request Validator | `RequestValidator`, `Field`, `require_fields()` |
| JSON Helper | `to_json()`, `from_json()`, `is_valid_json()` |
| Status Manager | `StatusManager` |
| Pagination | `paginate()`, `get_page_params()`, `build_meta()` |
| API Logger | `APILogger` |
| API Docs | `APIDocs` (OpenAPI and Swagger UI) |

## Responses

```python
from pyapihelper import ResponseBuilder

ResponseBuilder.success({"id": 1})
# {"success": True, "status_code": 200, "message": "Success", "data": {"id": 1}}

ResponseBuilder.error("User not found", 404)
# {"success": False, "status_code": 404, "message": "User not found",
#  "error": {"code": "NOT_FOUND"}}
```

## Validation and error handling

```python
from pyapihelper import Field, RequestValidator, handle_error

validator = RequestValidator({
    "name": Field(str, min_length=2),
    "email": Field(str, email=True),
    "age": Field(int, required=False, min_value=18),
})

try:
    data = validator.validate({"name": "A"})
except Exception as error:
    body, status = handle_error(error)  # status == 422
```

`body["error"]["details"]` lists every failing field. Fields not in the schema
are dropped, or rejected with `strict=True`. Exceptions that are not an
`APIError` become a generic 500 so internal details are not exposed.

## Nested data

```python
validator = RequestValidator({
    "address": Field(dict, schema={"city": Field(str)}),
    "items": Field(list, max_length=50, items=Field(dict, schema={
        "quantity": Field(int, min_value=1),
    })),
})
```

Errors name the exact value, such as `address.city` or `items[0].quantity`.
At most 100 errors are reported. Set `max_length` on lists from untrusted
clients.

## API docs

```python
from pyapihelper import APIDocs

docs = APIDocs("Orders API", "1.0.0")
docs.add("post", "/orders", request=validator, status_code=201)
docs.add("get", "/orders/<int:order_id>", errors=[404])
docs.add("get", "/orders", paginated=True)

docs.to_dict()           # serve as /openapi.json
docs.swagger_ui_html()   # serve as /docs
```

Each route is registered by hand with `add()`. Custom `validator` functions do
not appear in the docs. The Swagger UI page loads its files from unpkg.com, so
do not serve it where third-party scripts are not allowed. See
`examples/flask_docs.py` for a runnable app.

## Pagination

```python
from pyapihelper import paginate

paginate(users, page="2", per_page="10")  # per_page is capped at 100
```

When a database does the slicing, use `get_page_params()` and `build_meta()`.

## Logging

```python
from pyapihelper import APILogger

logger = APILogger(console=True, log_file="api.log")
logger.log_request("GET", "/users", 200, duration_ms=12.5)
```

Query strings are not logged. For unexpected exceptions only the type and stack
locations are logged; pass `log_exception_messages=True` to include messages.
`APIError` messages are always logged, so keep secrets out of them.

## JSON

`to_json()` also handles dates, `Decimal` (as a string), `UUID`, `Enum`, sets
and dataclasses. `from_json()` raises `BadRequestError` on invalid input.

## Flask example

```python
from flask import Flask, request
from werkzeug.exceptions import HTTPException
from pyapihelper import APIError, ResponseBuilder, handle_error, require_fields

app = Flask(__name__)

@app.errorhandler(APIError)
def on_api_error(error):
    return handle_error(error)

@app.errorhandler(Exception)
def on_unexpected_error(error):
    if isinstance(error, HTTPException):  # keep Flask's own 404, 405, ...
        return error
    return handle_error(error)

@app.post("/users")
def create_user():
    data = request.get_json(silent=True)
    require_fields(data, ["name", "email"])
    return ResponseBuilder.created(data), 201
```

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest --cov
mypy
python -m build
```

## License

MIT
