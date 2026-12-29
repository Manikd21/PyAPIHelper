"""PyAPIHelper: small building blocks for consistent APIs."""

from .exceptions import (
    APIError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    InternalServerError,
    NotFoundError,
    TooManyRequestsError,
    UnauthorizedError,
    ValidationError,
    handle_error,
)
from .json_utils import from_json, is_valid_json, to_json
from .logger import (
    APILogger,
    JSONFormatter,
    TextFormatter,
    bind_context,
    get_request_id,
    redact,
    reset_context,
    reset_request_id,
    set_request_id,
    start_context,
)
from .openapi import APIDocs, field_schema
from .pagination import (
    build_links,
    build_meta,
    cursor_paginate,
    decode_cursor,
    encode_cursor,
    get_page_params,
    paginate,
    paginate_query,
    parse_sort,
)
from .response import ResponseBuilder, error_response, success_response
from .status import StatusManager
from .validators import (
    Field,
    RequestValidator,
    is_email,
    require_fields,
    validate_model,
)

__version__ = "0.8.0"

__all__ = [
    "APIDocs",
    "APIError",
    "APILogger",
    "BadRequestError",
    "ConflictError",
    "Field",
    "ForbiddenError",
    "InternalServerError",
    "JSONFormatter",
    "NotFoundError",
    "RequestValidator",
    "ResponseBuilder",
    "StatusManager",
    "TextFormatter",
    "TooManyRequestsError",
    "UnauthorizedError",
    "ValidationError",
    "bind_context",
    "build_links",
    "build_meta",
    "cursor_paginate",
    "decode_cursor",
    "encode_cursor",
    "error_response",
    "field_schema",
    "from_json",
    "get_page_params",
    "get_request_id",
    "handle_error",
    "is_email",
    "is_valid_json",
    "paginate",
    "paginate_query",
    "parse_sort",
    "redact",
    "require_fields",
    "reset_context",
    "reset_request_id",
    "set_request_id",
    "start_context",
    "success_response",
    "to_json",
    "validate_model",
]
