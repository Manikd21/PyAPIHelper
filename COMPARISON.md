# PyAPIHelper: what it is and how it compares

As of 29 December 2026, PyAPIHelper 0.8.0.

## What is it?

A small Python library for the work every API project repeats. The core has no
dependencies, and there are adapters for Flask, Django and FastAPI.

| Feature | What you get |
| --- | --- |
| Responses | One JSON format for success and error |
| Error handling | Ready exceptions; unexpected errors do not leak details |
| Validation | Nested data, lists, dates, UUIDs, cross-field rules; Pydantic models optional |
| Pagination | Offset and cursor, lists and databases, page links, safe sorting |
| Logging | Request ID, JSON format, password masking, rotation, background writing, bound context, processors; by default a full queue or rotation does not discard logs |
| API docs | OpenAPI 3.1 and Swagger UI, built from your routes |

## Why does it exist?

Teams often write their own response, error, validation and pagination helpers
in every project, a little differently each time. Changing framework means
writing them again. PyAPIHelper gives one behaviour across frameworks.

## Competitors

### Closest to our idea

**[Protogrid](https://pypi.org/project/protogrid/)** (1.0.0): a standard response
envelope for FastAPI, Flask and Django.

- Pros: very small; no runtime dependencies; pagination metadata, timestamp and
  request ID in every response.
- Cons: its page does not describe input validation, logging or API docs; marked
  alpha; one maintainer.

### Web frameworks and API toolkits

| Library | Pros | Cons for our use case |
| --- | --- | --- |
| [FastAPI](https://pypi.org/project/fastapi/) | Automatic validation and docs from type hints; async; very widely used | It is a framework, so an existing Flask or Django app must move to it; depends on Pydantic and Starlette |
| [Django REST Framework](https://pypi.org/project/djangorestframework/) | Mature; serializers, authentication, browsable API, built-in pagination | Django only; more to learn |
| [Django Ninja](https://pypi.org/project/django-ninja/) | Type-hint validation and automatic docs for Django | Django only; uses Pydantic |
| [APIFlask](https://pypi.org/project/apiflask/) | Validation, serialization, automatic docs, authentication support | Flask only |
| [Litestar](https://pypi.org/project/litestar/) | Fast validation, standard problem-detail errors, many plugins | It is a separate framework |

### Single-purpose libraries

| Library | Pros | Cons for our use case |
| --- | --- | --- |
| Pydantic | Powerful and fast validation | Validation only |
| marshmallow | Mature validation and serialization | Validation and serialization only |
| structlog | Very flexible structured logging | Logging only |
| Loguru | Very easy logging setup | Logging only |

## Where we are better

- **One behaviour in three frameworks.** The same responses, errors and
  validation in Flask, Django and FastAPI.
- **Several jobs, no required dependencies.** Protogrid also has none, but its
  page describes fewer features.
- **Easy to add to an existing app.** No rewrite or change of framework.
- **Careful defaults.** Exception messages and query strings stay out of logs;
  cursors are signed.
- **Shared log files.** Several worker processes can rotate one file without
  losing lines (tested on Linux).

## Where we are weaker

- **New library.** No known users and no production history.
- **Not on PyPI yet.** Install is from GitHub.
- **Validation** is less capable than Pydantic unless you pass a Pydantic model.
- **API docs** show request fields well but not the fields of response data.
  FastAPI does this better.
- **Django docs** need `require_methods()` on a function view to show its real
  methods. Without it the view is guessed to be GET or POST.
- **No authentication**, rate limiting or database layer.
- **Logging** has bound context and processors, but structlog is still more
  configurable.
- **Not tested on Windows**, and no speed benchmarks.
- **Old log files are never deleted** by default, so disk space must be watched.
- **Background logging** loses queued records if the process is killed. The
  default mode does not.
- **No outside code review** yet.

## When to use it

| Situation | Suggestion |
| --- | --- |
| Small or medium Flask or Django API | Good fit |
| Several services on different frameworks that need one response format | Good fit |
| New project built fully on FastAPI | Use FastAPI's own features; add this only for the response format or logging |
| Large Django project already on DRF | Stay with DRF |
| Authentication or very complex data models are central | Use a full framework |

## Project status

| Item | State on 29 December 2026 |
| --- | --- |
| Tests | 181 passing on Python 3.9 to 3.14, on Linux |
| Type check | mypy strict, no errors |
| Frameworks tested | Flask, Django, FastAPI |
| Databases tested | SQLite and PostgreSQL 16 (pagination) |
| Published on GitHub | 0.8.0 |
| Published on PyPI | No |

Next steps: try it in one real project, publish to TestPyPI, then to PyPI.

## How this comparison was made

Facts about Protogrid, FastAPI, Django REST Framework, Django Ninja, APIFlask and
Litestar come from their PyPI pages, read on 29 December 2026. DRF's built-in
pagination and the single-purpose libraries are described from general knowledge.
No competitor was installed or benchmarked side by side, and a feature missing
from a page may still exist. Check each project before deciding.
