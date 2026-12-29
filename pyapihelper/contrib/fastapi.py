"""FastAPI adapter.

    from pyapihelper.contrib.fastapi import init_app
    init_app(app)
"""

import time
from typing import Any, Awaitable, Callable, Dict, Iterator, Optional, Tuple

import fastapi.routing
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..exceptions import APIError, ValidationError, handle_error
from ..json_utils import from_json
from ..logger import (
    APILogger,
    get_request_id,
    reset_context,
    reset_request_id,
    set_request_id,
    start_context,
)
from ..status import StatusManager
from ..openapi import body_schema, query_parameters
from ..validators import check_validator, list_fields, validate_with


def json_response(body: Dict[str, Any]) -> JSONResponse:
    """Turn a ``ResponseBuilder`` or ``paginate`` result into a response."""
    return JSONResponse(jsonable_encoder(body), status_code=body["status_code"])


def validate_body(validator: Any) -> Callable[[Request], Awaitable[Any]]:
    """Dependency that validates the JSON body: ``Depends(validate_body(v))``.

    ``validator`` is a ``RequestValidator`` or a Pydantic model.
    """
    check_validator(validator)

    async def dependency(request: Request) -> Any:
        return validate_with(validator, from_json(await request.body()))

    setattr(dependency, "_pyapihelper", ("request", validator))
    return dependency


def validate_query(validator: Any) -> Callable[[Request], Awaitable[Any]]:
    """Dependency that validates the query string."""
    check_validator(validator)
    many = list_fields(validator)

    async def dependency(request: Request) -> Any:
        params = request.query_params
        raw = {
            name: params.getlist(name) if name in many else params[name]
            for name in params
        }
        return validate_with(validator, raw, coerce=True)

    setattr(dependency, "_pyapihelper", ("query", validator))
    return dependency


def _validators(dependant: Any) -> Iterator[Tuple[str, Any]]:
    for child in dependant.dependencies:
        info = getattr(child.call, "_pyapihelper", None)
        if info:
            yield info
        yield from _validators(child)


def _api_routes(routes: Any) -> Iterator[Any]:
    # Newer FastAPI versions keep included routers nested.
    contexts = getattr(fastapi.routing, "iter_route_contexts", None)
    if contexts is not None:
        yield from contexts(routes)
    else:
        yield from (r for r in routes if isinstance(r, APIRoute))


def _describe(app: FastAPI, schema: Dict[str, Any]) -> None:
    """Add the fields of ``validate_body`` and ``validate_query`` to the schema."""
    for route in _api_routes(app.routes):
        dependant = getattr(route, "dependant", None)
        path = getattr(route, "path_format", None)
        if dependant is None or path not in schema.get("paths", {}):
            continue
        for kind, validator in _validators(dependant):
            components = schema.setdefault("components", {}).setdefault("schemas", {})
            for method in route.methods or []:
                operation = schema["paths"][path].get(method.lower())
                if operation is None:
                    continue
                if kind == "request":
                    content = {"schema": body_schema(validator, components)}
                    operation["requestBody"] = {
                        "required": True,
                        "content": {"application/json": content},
                    }
                else:
                    operation.setdefault("parameters", []).extend(
                        query_parameters(validator, components)
                    )


def _extend_openapi(app: FastAPI) -> None:
    original = app.openapi
    described: Optional[Dict[str, Any]] = None

    def openapi() -> Dict[str, Any]:
        nonlocal described
        schema = original()
        # FastAPI caches the schema, so add to each one only once.
        if schema is not described:
            _describe(app, schema)
            described = schema
        return schema

    setattr(app, "openapi", openapi)


class _RequestContext:
    """ASGI middleware that sets the request ID and logs each request."""

    def __init__(self, app: ASGIApp, logger: Optional[APILogger] = None) -> None:
        self.app = app
        self.logger = logger

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        token = set_request_id(request.headers.get("x-request-id"))
        request_id = str(get_request_id())
        context = start_context()
        # The handler for unexpected errors runs outside this middleware.
        scope["pyapihelper.request_id"] = request_id
        start = time.perf_counter()
        status = 500  # stays 500 if the application raises

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            if self.logger is not None:
                duration = (time.perf_counter() - start) * 1000
                self.logger.log_request(scope["method"], scope["path"], status, duration)
            reset_context(context)
            reset_request_id(token)


def init_app(app: FastAPI, logger: Optional[APILogger] = None) -> None:
    """Make every error in ``app`` use the standard response format.

    Pass ``logger`` to also log each request. Call this before the app starts.
    """
    error_logger = logger or APILogger("uvicorn.error")

    async def on_api_error(request: Request, error: Exception) -> Response:
        return json_response(handle_error(error)[0])

    async def on_parameter_error(request: Request, error: Exception) -> Response:
        assert isinstance(error, RequestValidationError)
        details = {".".join(map(str, e["loc"])): e["msg"] for e in error.errors()}
        return json_response(ValidationError(details=details).to_response())

    async def on_http_error(request: Request, error: Exception) -> Response:
        assert isinstance(error, HTTPException)
        if error.status_code < 400:
            return await http_exception_handler(request, error)
        text = isinstance(error.detail, str)
        api_error = APIError(
            error.detail if text else StatusManager.phrase(error.status_code),
            status_code=error.status_code,
            error_code="HTTP_ERROR",
            details=None if text else error.detail,
        )
        response = json_response(api_error.to_response())
        response.headers.update(error.headers or {})
        return response

    async def on_unexpected_error(request: Request, error: Exception) -> Response:
        token = set_request_id(request.scope.get("pyapihelper.request_id"))
        try:
            response = json_response(handle_error(error, error_logger)[0])
            response.headers["X-Request-ID"] = str(get_request_id())
            return response
        finally:
            reset_request_id(token)

    app.add_exception_handler(APIError, on_api_error)
    app.add_exception_handler(RequestValidationError, on_parameter_error)
    app.add_exception_handler(HTTPException, on_http_error)
    app.add_exception_handler(Exception, on_unexpected_error)

    app.add_middleware(_RequestContext, logger=logger)
    _extend_openapi(app)
