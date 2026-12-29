"""HTTP status code management built on the standard library."""

from http import HTTPStatus


class StatusManager:
    """Look up and classify HTTP status codes.

    The standard codes are also available through ``http.HTTPStatus``, for
    example ``HTTPStatus.CREATED``.
    """

    @staticmethod
    def is_valid(code: int) -> bool:
        """Return True if ``code`` is a registered HTTP status code."""
        try:
            HTTPStatus(code)
        except ValueError:
            return False
        return True

    @staticmethod
    def phrase(code: int) -> str:
        """Return the reason phrase for ``code``, or "Unknown Status"."""
        try:
            return HTTPStatus(code).phrase
        except ValueError:
            return "Unknown Status"

    @staticmethod
    def is_success(code: int) -> bool:
        return 200 <= code < 300

    @staticmethod
    def is_redirect(code: int) -> bool:
        return 300 <= code < 400

    @staticmethod
    def is_client_error(code: int) -> bool:
        return 400 <= code < 500

    @staticmethod
    def is_server_error(code: int) -> bool:
        return 500 <= code < 600

    @classmethod
    def is_error(cls, code: int) -> bool:
        return cls.is_client_error(code) or cls.is_server_error(code)
