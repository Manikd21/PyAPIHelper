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
from .logger import APILogger
from .openapi import APIDocs, field_schema
from .pagination import build_meta, get_page_params, paginate
from .response import ResponseBuilder, error_response, success_response
from .status import StatusManager
from .validators import Field, RequestValidator, is_email, require_fields

__version__ = "0.2.0"

__all__ = [
    "APIDocs",
    "APIError",
    "APILogger",
    "BadRequestError",
    "ConflictError",
    "Field",
    "ForbiddenError",
    "InternalServerError",
    "NotFoundError",
    "RequestValidator",
    "ResponseBuilder",
    "StatusManager",
    "TooManyRequestsError",
    "UnauthorizedError",
    "ValidationError",
    "build_meta",
    "error_response",
    "field_schema",
    "from_json",
    "get_page_params",
    "handle_error",
    "is_email",
    "is_valid_json",
    "paginate",
    "require_fields",
    "success_response",
    "to_json",
]
