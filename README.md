<p align="center">
  <img src="https://raw.githubusercontent.com/Manikd21/PyAPIHelper/main/assets/logo.svg" width="140" alt="MM Innovations logo">
</p>

<p align="center">
  <strong>MM INNOVATIONS</strong><br>
  Building simple. Innovative software.
</p>

# PyAPIHelper

**One Core. Every Framework.** The first open-source product from MM Innovations.

A lightweight Python library for common API tasks. It has no dependencies and
works with Flask, FastAPI, Django or plain Python. Requires Python 3.9+.

## Installation

```bash
pip install pyapihelper
```

The core has no dependencies. The adapters below use the Flask, Django or
FastAPI that your project already has.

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

With an adapter your routes are read automatically (see below). `add()` is for
other frameworks, or to describe a route in more detail. Custom `validator` functions do
not appear in the docs. The Swagger UI page loads its files from unpkg.com, so
do not serve it where third-party scripts are not allowed. See
`examples/flask_docs.py` for a runnable app.

## Advanced validation

```python
from datetime import date
from pyapihelper import Field, RequestValidator

def dates_in_order(data):
    if data["end"] < data["start"]:
        return {"end": "must not be before start"}

report = RequestValidator(
    {
        "start": Field(date),
        "end": Field(date),
        "title": Field(str, strip=True, default="Report"),
        "limit": Field(int, default=10, max_value=100),
    },
    rules=[dates_in_order],
)

report.validate({"start": "2026-01-01", "end": "2026-02-01"})
report.validate({"start": "2026-01-01", "end": "2026-02-01", "limit": "5"}, coerce=True)
```

`date`, `datetime` and `UUID` fields return Python objects. `coerce=True`
converts text to numbers and booleans, for query strings. The adapters provide
`validate_query()` for that.

## Pydantic models

For richer validation than `Field` offers, use a Pydantic model and keep the
same error format:

```python
from pydantic import BaseModel
from pyapihelper import validate_model

class User(BaseModel):
    name: str
    age: int

user = validate_model(User, {"name": "Asha", "age": 30})
```

## Pagination

```python
from pyapihelper import cursor_paginate, decode_cursor, paginate, paginate_query, parse_sort

# A list, with next/prev links
paginate(users, page="2", per_page="10", url="/users?role=admin")

# A database: only the requested rows are loaded
paginate_query(total, lambda offset, limit: fetch_users(offset, limit), page=2)

# Sorting limited to the columns you allow
parse_sort("-created,name", allowed=["created", "name"])
```

`per_page` is capped at 100. For large tables use cursor pagination:

```python
after = decode_cursor(cursor, SECRET) if cursor else 0
rows = fetch_after(after, limit=per_page + 1)  # ordered by id
cursor_paginate(rows, per_page, key=lambda row: row["id"], secret=SECRET)
```

Keep `SECRET` out of your source code. A cursor is signed, not encrypted.

## Logging

```python
from pyapihelper import APILogger

logger = APILogger(
    console=True,
    log_file="api.log",
    max_bytes=10_000_000,   # rotate the file
    json_format=True,       # one JSON object per line
    slow_ms=500,            # warn about slow requests
)
logger.log_request("POST", "/login", 200, 12.5, user="asha", password="x")  # password is masked
```

### Context, events and processors

```python
from pyapihelper import APILogger, bind_context

def add_service(fields):
    fields["service"] = "orders"
    return fields  # return None to drop the record

logger = APILogger(console=True, processors=[add_service])
payments = logger.bind(component="payments")   # on every record from `payments`
bind_context(user_id=42)                       # on every record in this request
payments.info("payment captured", amount=500)
```

The adapters clear `bind_context` fields when a request ends. In FastAPI, fields
bound inside a plain `def` endpoint apply to logs written there, not to the
adapter's request line.

With a framework adapter every request gets an ID. It is returned in the
`X-Request-ID` header and added to every record from `APILogger`. A plain ID
sent by the client is reused, so you can follow a request across services.

With `background=True`, file and console output is written by a separate thread,
so a slow disk does not hold up requests:

```python
logger = APILogger(log_file="api.log", background=True)
logger.log_request("GET", "/users", 200)
logger.close()  # flush; also happens at normal exit
```

If the queue fills up, logging waits for room, so records are not dropped. Set
`drop_when_full=True` if requests must never wait; the number lost is then in
`logger.dropped` (per process). Records still queued are lost if a process is
killed or crashes.
Handlers that your application configures itself are not moved to the
background.

### Several worker processes

Workers on one machine can share a log file, including with rotation. A
`<file>.lock` file next to it coordinates them. Use a local disk, not a network
share. In containers, `APILogger(console=True)` and letting the platform collect
the output is usually simpler.

### Not losing logs

The defaults do not throw logs away:

- Rotation keeps every old file (`api.log.1` is the oldest). Set `backup_count`
  to delete old ones. Without it you must archive or clear them yourself, or the
  disk fills up.
- Without `background=True`, a written line survives a crashed or killed
  process. Use `fsync=True` to also survive a power cut; it is much slower.
- A full disk or a file without write permission still loses records. Python
  prints a logging error to stderr.

Masking works on field names, not on free text. Query strings are not logged.
For unexpected exceptions only the type and stack locations are logged; pass
`log_exception_messages=True` to include messages. `APIError` messages are
always logged, so keep secrets out of them.

## JSON

`to_json()` also handles dates, `Decimal` (as a string), `UUID`, `Enum`, sets
and dataclasses. `from_json()` raises `BadRequestError` on invalid input.

## Framework adapters

Tested with Flask, Django and FastAPI. Each adapter gives you
`json_response()`, `validate_body()` and the standard format for errors.

### Flask

```python
from flask import Flask
from pyapihelper import Field, RequestValidator, ResponseBuilder
from pyapihelper.contrib.flask import init_app, json_response, validate_body

app = Flask(__name__)
init_app(app)
user = RequestValidator({"name": Field(str)})

@app.post("/users")
@validate_body(user)
def create_user(data):
    return json_response(ResponseBuilder.created(data))
```

`init_app(app, logger=APILogger(console=True), docs=APIDocs("My API"))` also
logs requests and serves `/docs`. Your routes appear there automatically. Put
`@validate_body` below the route decorator so its fields are found.

### FastAPI

```python
from fastapi import Depends, FastAPI
from pyapihelper import Field, RequestValidator, ResponseBuilder
from pyapihelper.contrib.fastapi import init_app, validate_body

app = FastAPI()
init_app(app)
user = RequestValidator({"name": Field(str)})

@app.post("/users", status_code=201)
def create_user(data: dict = Depends(validate_body(user))):
    return ResponseBuilder.created(data)
```

Fields checked by `validate_body()` and `validate_query()` are added to
FastAPI's own `/docs`.

### Django

```python
# settings.py
MIDDLEWARE = [
    "pyapihelper.contrib.django.PyAPIHelperMiddleware",  # put it first
    # ...your other middleware
]
```

```python
# views.py
from django.views.decorators.csrf import csrf_exempt
from pyapihelper import Field, RequestValidator, ResponseBuilder
from pyapihelper.contrib.django import json_response, validate_body

user = RequestValidator({"name": Field(str)})

@csrf_exempt  # only for APIs that do not use cookie authentication
@validate_body(user)
def create_user(request, data):
    return json_response(ResponseBuilder.created(data))
```

The middleware applies to paths starting with `/api/`. Change this with
`PYAPIHELPER_PATH_PREFIX`. To serve docs, add
`path("api/", include(docs_urls(APIDocs("My API"))))` to your URLs. URLs under
the prefix appear automatically. Declare a function view's methods so the docs
are right:

```python
@csrf_exempt
@require_methods("PUT", "PATCH")   # from pyapihelper.contrib.django
@validate_body(user)
def update_user(request, data): ...
```

Without it, a view with `validate_body` is shown as POST and any other as GET.
`validate_body` checks every allowed method, so keep GET in a separate view.

### Pydantic models

`validate_body()` and `validate_query()` also accept a Pydantic v2 model in all
three adapters. The view then receives a model instance, errors keep the
standard format, and the docs show the model. Pydantic is not installed by this
library.

```python
class User(BaseModel):
    name: str

@app.post("/users")
@validate_body(User, status_code=201)  # FastAPI: Depends(validate_body(User))
def create_user(data):
    return json_response(ResponseBuilder.created(data.model_dump()))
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
