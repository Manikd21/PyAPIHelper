"""Django adapter. Add this to ``MIDDLEWARE`` in your settings:

    "pyapihelper.contrib.django.PyAPIHelperMiddleware"

It applies to paths that start with ``PYAPIHELPER_PATH_PREFIX`` (default
``"/api/"``), so HTML pages and the admin keep Django's own error pages. Set
``PYAPIHELPER_LOG_REQUESTS = True`` to log each of those requests.
"""

import time
from functools import wraps
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from django.conf import settings
from django.core.exceptions import BadRequest, PermissionDenied, SuspiciousOperation
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.urls import get_resolver, path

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
from ..status import StatusManager
from ..validators import check_validator, list_fields, validate_with


def json_response(body: Dict[str, Any]) -> JsonResponse:
    """Turn a ``ResponseBuilder`` or ``paginate`` result into a response."""
    return JsonResponse(body, status=body["status_code"])


def _remember(wrapper: Any, view: Any, **info: Any) -> None:
    # A new dict, so stacked decorators do not change each other's.
    wrapper._pyapihelper = {**getattr(view, "_pyapihelper", {}), **info}


def validate_body(validator: Any, status_code: int = 200) -> Callable[..., Any]:
    """Validate the JSON body and pass it to the view as ``data``.

    ``validator`` is a ``RequestValidator`` or a Pydantic model.
    ``status_code`` is the success status shown in the docs. CSRF protection is
    left on. Add ``csrf_exempt`` yourself for APIs that do not use cookie
    authentication.
    """
    check_validator(validator)

    def decorator(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
            data = validate_with(validator, from_json(request.body))
            return view(request, *args, data=data, **kwargs)

        _remember(wrapper, view, request=validator, status_code=status_code)
        return wrapper

    return decorator


def validate_query(validator: Any) -> Callable[..., Any]:
    """Validate the query string and pass it to the view as ``query``."""
    check_validator(validator)
    many = list_fields(validator)

    def decorator(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
            raw = {
                name: request.GET.getlist(name) if name in many else request.GET[name]
                for name in request.GET
            }
            query = validate_with(validator, raw, coerce=True)
            return view(request, *args, query=query, **kwargs)

        _remember(wrapper, view, query=validator)
        return wrapper

    return decorator


def require_methods(*methods: str) -> Callable[..., Any]:
    """Allow only these HTTP methods, and show them in the docs.

    Put it above ``validate_body``, so a wrong method gets 405 before the body
    is checked.
    """
    allowed = tuple(m.upper() for m in methods)
    if not allowed:
        raise ValueError("require_methods() needs at least one method")

    def decorator(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
            if request.method not in allowed:
                response = _error(405)
                response["Allow"] = ", ".join(allowed)
                return response
            return view(request, *args, **kwargs)

        _remember(wrapper, view, methods=allowed)
        return wrapper

    return decorator


def _routes(patterns: Any, prefix: str) -> Iterator[Tuple[str, Any]]:
    for entry in patterns:
        route = getattr(entry.pattern, "_route", None)
        if route is None:  # regular expression patterns are not described
            continue
        if hasattr(entry, "url_patterns"):
            yield from _routes(entry.url_patterns, prefix + route)
        else:
            yield prefix + route, entry.callback


def _document(docs: APIDocs) -> APIDocs:
    """Add the URLs under the API prefix to a copy of ``docs``.

    A function view shows the methods given to ``require_methods``. Django does
    not record them otherwise, so then a view with ``validate_body`` is shown as
    POST and any other as GET. Class-based views show the methods they define.
    Paths added with ``docs.add`` are left alone.
    """
    result = docs.copy()
    api_prefix = getattr(settings, "PYAPIHELPER_PATH_PREFIX", "/api/")
    for url, view in _routes(get_resolver().url_patterns, "/"):
        if not url.startswith(api_prefix) or result.has(url):
            continue
        if getattr(view, "_pyapihelper_docs", False):
            continue
        view_class = getattr(view, "view_class", None)
        if view_class is None:
            known = getattr(view, "_pyapihelper", {})
            guess = ("post",) if "request" in known else ("get",)
            handlers = [
                (m.lower(), view)
                for m in known.get("methods", guess)
                if m not in ("HEAD", "OPTIONS")
            ]
        else:
            handlers = [
                (name, getattr(view_class, name))
                for name in ("get", "post", "put", "patch", "delete")
                if hasattr(view_class, name)
            ]
        for method, handler in handlers:
            info = getattr(handler, "_pyapihelper", {})
            body = info.get("request") if method != "get" else None
            result.add(
                method,
                url,
                summary=(handler.__doc__ or "").strip().split("\n")[0],
                request=body,
                query=info.get("query"),
                status_code=info.get("status_code", 200) if body else 200,
                errors=[400] if body else [],
            )
    return result


def docs_urls(docs: APIDocs, auto: bool = True) -> List[Any]:
    """URL patterns for ``openapi.json`` and ``docs``.

    Routes under the API prefix are included unless ``auto`` is False.
    """

    def spec(request: HttpRequest) -> JsonResponse:
        return JsonResponse((_document(docs) if auto else docs).to_dict())

    def page(request: HttpRequest) -> HttpResponse:
        url = request.path[: -len("docs")] + "openapi.json"
        return HttpResponse(docs.swagger_ui_html(url))

    setattr(spec, "_pyapihelper_docs", True)
    setattr(page, "_pyapihelper_docs", True)
    return [path("openapi.json", spec), path("docs", page)]


def _error(status: int) -> JsonResponse:
    error = APIError(
        StatusManager.phrase(status), status_code=status, error_code="HTTP_ERROR"
    )
    return json_response(error.to_response())


class PyAPIHelperMiddleware:
    """Make errors on API paths use the standard response format."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response
        self.logger = APILogger("django.request")

    def _applies(self, request: HttpRequest) -> bool:
        prefix = getattr(settings, "PYAPIHELPER_PATH_PREFIX", "/api/")
        return bool(request.path_info.startswith(prefix))

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not self._applies(request):
            return self.get_response(request)
        token = set_request_id(request.headers.get("X-Request-ID"))
        context = start_context()
        try:
            return self._handle(request)
        finally:
            reset_context(context)
            reset_request_id(token)

    def _handle(self, request: HttpRequest) -> HttpResponse:
        start = time.perf_counter()
        response = self.get_response(request)

        # Errors Django answers itself, such as an unknown URL or a CSRF failure.
        content_type = response.get("Content-Type", "")
        if response.status_code >= 400 and "json" not in content_type:
            replacement = _error(response.status_code)
            if "Allow" in response:
                replacement["Allow"] = response["Allow"]
            response = replacement

        if getattr(settings, "PYAPIHELPER_LOG_REQUESTS", False):
            duration = (time.perf_counter() - start) * 1000
            self.logger.log_request(
                str(request.method), request.path, response.status_code, duration
            )
        response["X-Request-ID"] = str(get_request_id())
        return response

    def process_exception(
        self, request: HttpRequest, error: Exception
    ) -> Optional[HttpResponse]:
        if not self._applies(request):
            return None
        if isinstance(error, Http404):
            return _error(404)
        if isinstance(error, PermissionDenied):
            return _error(403)
        if isinstance(error, (BadRequest, SuspiciousOperation)):
            return _error(400)
        logger = None if isinstance(error, APIError) else self.logger
        return json_response(handle_error(error, logger)[0])
