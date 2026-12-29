"""Standard API response format.

Every response is a plain dict, so any web framework can serialise it::

    {"success": true,  "status_code": 200, "message": "...", "data": ...}
    {"success": false, "status_code": 404, "message": "...",
     "error": {"code": "NOT_FOUND", "details": ...}}
"""

from typing import Any, Dict, Optional

from .status import StatusManager


class ResponseBuilder:
    """Build success and error responses with a consistent shape."""

    @staticmethod
    def success(
        data: Any = None,
        message: str = "Success",
        status_code: int = 200,
        meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not StatusManager.is_success(status_code):
            raise ValueError(f"success() needs a 2xx status code, got {status_code}")

        response: Dict[str, Any] = {
            "success": True,
            "status_code": int(status_code),
            "message": message,
            "data": data,
        }
        if meta is not None:
            response["meta"] = meta
        return response

    @classmethod
    def created(cls, data: Any = None, message: str = "Resource created") -> Dict[str, Any]:
        return cls.success(data=data, message=message, status_code=201)

    @staticmethod
    def error(
        message: str = "An error occurred",
        status_code: int = 400,
        error_code: Optional[str] = None,
        details: Any = None,
    ) -> Dict[str, Any]:
        if not StatusManager.is_error(status_code):
            raise ValueError(f"error() needs a 4xx or 5xx status code, got {status_code}")

        if error_code is None:
            phrase = StatusManager.phrase(status_code)
            error_code = phrase.upper().replace(" ", "_").replace("-", "_")

        error: Dict[str, Any] = {"code": error_code}
        if details is not None:
            error["details"] = details

        return {
            "success": False,
            "status_code": int(status_code),
            "message": message,
            "error": error,
        }


success_response = ResponseBuilder.success
error_response = ResponseBuilder.error
