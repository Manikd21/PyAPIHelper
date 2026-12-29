"""API exceptions and the error handler that turns them into responses."""

from typing import Any, Dict, Optional, Tuple

from .logger import APILogger
from .response import ResponseBuilder


class APIError(Exception):
    """Base class for errors that are safe to show to API clients.

    Subclasses set the class attributes; any of them can be overridden per
    instance.
    """

    status_code = 400
    error_code = "BAD_REQUEST"
    message = "Bad request"

    def __init__(
        self,
        message: Optional[str] = None,
        *,
        status_code: Optional[int] = None,
        error_code: Optional[str] = None,
        details: Any = None,
    ) -> None:
        if message is not None:
            self.message = message
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code
        self.details = details
        super().__init__(self.message)

    def to_response(self) -> Dict[str, Any]:
        return ResponseBuilder.error(
            message=self.message,
            status_code=self.status_code,
            error_code=self.error_code,
            details=self.details,
        )


class BadRequestError(APIError):
    pass


class UnauthorizedError(APIError):
    status_code = 401
    error_code = "UNAUTHORIZED"
    message = "Authentication required"


class ForbiddenError(APIError):
    status_code = 403
    error_code = "FORBIDDEN"
    message = "You do not have permission to perform this action"


class NotFoundError(APIError):
    status_code = 404
    error_code = "NOT_FOUND"
    message = "Resource not found"


class ConflictError(APIError):
    status_code = 409
    error_code = "CONFLICT"
    message = "Resource conflict"


class ValidationError(APIError):
    status_code = 422
    error_code = "VALIDATION_ERROR"
    message = "Validation failed"


class TooManyRequestsError(APIError):
    status_code = 429
    error_code = "TOO_MANY_REQUESTS"
    message = "Too many requests"


class InternalServerError(APIError):
    status_code = 500
    error_code = "INTERNAL_SERVER_ERROR"
    message = "Internal server error"


def handle_error(
    error: BaseException, logger: Optional[APILogger] = None
) -> Tuple[Dict[str, Any], int]:
    """Convert an exception into ``(response_body, status_code)``.

    An ``APIError`` keeps its own message. Any other exception becomes a
    generic 500, so internal details never reach the client. Pass a
    ``logger`` to record the original exception.
    """
    if isinstance(error, APIError):
        api_error = error
    else:
        api_error = InternalServerError()

    if logger is not None:
        logger.log_error(error, status_code=api_error.status_code)

    return api_error.to_response(), api_error.status_code
