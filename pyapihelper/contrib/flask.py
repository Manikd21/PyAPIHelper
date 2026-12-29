"""Flask adapter.

    from pyapihelper.contrib.flask import init_app
    init_app(app)
"""

import time
from functools import wraps
from typing import Any, Callable, Optional

from flask import Flask, Response, g, jsonify, request
from werkzeug.exceptions import HTTPException

from ..exceptions import APIError, handle_error
from ..json_utils import from_json
from ..logger import (
    APILogger,
    get_request_id,
    reset_context,
    reset_request_id,
    set_request_id,
    start_context,
)
from ..openapi import APIDocs
from ..response import ResponseBuilder
from ..validators import check_validator, list_fields, validate_with


def json_response(body: "dict[str, Any]") -> Response:
    """Turn a ``ResponseBuilder`` or ``paginate`` result into a Flask response."""
    response = jsonify(body)
    response.status_code = body["status_code"]
    return response


def _remember(wrapper: Any, view: Any, **info: Any) -> None:
    # A new dict, so stacked decorators do not change each other's.
    wrapper._pyapihelper = {**getattr(view, "_pyapihelper", {}), **info}


def validate_body(validator: Any, status_code: int = 200) -> Callable[..., Any]:
    """Validate the JSON body and pass it to the view as ``data``.

    ``validator`` is a ``RequestValidator`` or a Pydantic model.
    ``status_code`` is the success status shown in the docs.
    """
    check_validator(validator)

    def decorator(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            data = validate_with(validator, from_json(request.get_data()))
            return view(*args, data=data, **kwargs)

        _remember(wrapper, view, request=validator, status_code=status_code)
        return wrapper

    return decorator


def validate_query(validator: Any) -> Callable[..., Any]:
    """Validate the query string and pass it to the view as ``query``."""
    check_validator(validator)
    many = list_fields(validator)

    def decorator(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            raw = {
                name: request.args.getlist(name) if name in many else request.args[name]
                for name in request.args
            }
            query = validate_with(validator, raw, coerce=True)
            return view(*args, query=query, **kwargs)

        _remember(wrapper, view, query=validator)
        return wrapper

    return decorator


def _document(app: Flask, docs: APIDocs) -> APIDocs:
    """Add the application's routes to a copy of ``docs``."""
    result = docs.copy()
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static" or rule.endpoint.startswith("pyapihelper_"):
            continue
        view = app.view_functions[rule.endpoint]
        info = getattr(view, "_pyapihelper", {})
        summary = (view.__doc__ or "").strip().split("\n")[0]
        for method in sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}):
            if result.has(rule.rule, method):  # added by hand
                continue
            body = info.get("request") if method != "GET" else None
            result.add(
                method,
                rule.rule,
                summary=summary,
                request=body,
                query=info.get("query"),
                status_code=info.get("status_code", 200) if body else 200,
                errors=[400] if body else [],
            )
    return result


def init_app(
    app: Flask,
    logger: Optional[APILogger] = None,
    docs: Optional[APIDocs] = None,
    auto_docs: bool = True,
) -> None:
    """Make every error in ``app`` use the standard response format.

    Pass ``logger`` to also log each request. Pass ``docs`` to serve them at
    ``/docs`` and ``/openapi.json``. The application's routes are included
    unless ``auto_docs`` is False.
    """
    # Handled errors no longer reach Flask's own logging, so log them here.
    error_logger = logger or APILogger(app.logger.name)

    @app.errorhandler(APIError)
    def on_api_error(error: APIError) -> Any:
        return handle_error(error)

    @app.errorhandler(HTTPException)
    def on_http_error(error: HTTPException) -> Any:
        if error.code is None or error.code < 400:  # redirects
            return error
        api_error = APIError(
            error.description, status_code=error.code, error_code="HTTP_ERROR"
        )
        headers = [h for h in error.get_headers() if h[0].lower() != "content-type"]
        return (*handle_error(api_error), headers)

    @app.errorhandler(Exception)
    def on_unexpected_error(error: Exception) -> Any:
        return handle_error(error, error_logger)

    @app.before_request
    def start_request() -> None:
        g.pyapihelper_token = set_request_id(request.headers.get("X-Request-ID"))
        g.pyapihelper_start = time.perf_counter()
        g.pyapihelper_context = start_context()

    @app.after_request
    def finish_request(response: Response) -> Response:
        request_id = get_request_id()
        if request_id:
            response.headers["X-Request-ID"] = request_id
        if logger is not None:
            start = g.get("pyapihelper_start")
            duration = None if start is None else (time.perf_counter() - start) * 1000
            logger.log_request(request.method, request.path, response.status_code, duration)
        return response

    @app.teardown_request
    def end_request(error: Optional[BaseException]) -> None:
        token = g.pop("pyapihelper_token", None)
        if token is not None:
            reset_request_id(token)
        context = g.pop("pyapihelper_context", None)
        if context is not None:
            reset_context(context)

    if docs is not None:
        def spec() -> Any:
            return (_document(app, docs) if auto_docs else docs).to_dict()

        app.add_url_rule("/openapi.json", "pyapihelper_openapi", spec)
        app.add_url_rule(
            "/docs",
            "pyapihelper_docs",
            lambda: docs.swagger_ui_html(request.script_root + "/openapi.json"),
        )
