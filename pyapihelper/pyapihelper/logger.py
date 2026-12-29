"""Logging for API requests and errors, built on the standard ``logging`` module."""

import logging
import traceback
from typing import Callable, Optional

_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

# Libraries should stay silent until the application configures logging.
logging.getLogger("pyapihelper").addHandler(logging.NullHandler())


def _clean(value: str) -> str:
    """Escape line breaks and control characters to prevent forged log lines."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in str(value))


class APILogger:
    """Track API requests and errors.

    By default records go to whatever logging the application has configured.
    Set ``console=True`` or ``log_file`` to have this logger write them itself.
    """

    def __init__(
        self,
        name: str = "pyapihelper",
        level: int = logging.INFO,
        console: bool = False,
        log_file: Optional[str] = None,
        log_exception_messages: bool = False,
    ) -> None:
        self.log_exception_messages = log_exception_messages
        self.logger = logging.getLogger(name)
        self.logger.setLevel(level)

        if console:
            self._add_handler("console", logging.StreamHandler)
        if log_file:
            self._add_handler(
                f"file:{log_file}",
                lambda: logging.FileHandler(log_file, encoding="utf-8"),
            )

    def _add_handler(self, key: str, factory: Callable[[], logging.Handler]) -> None:
        # Creating a second APILogger with the same name must not duplicate output.
        if any(getattr(h, "_pyapihelper_key", None) == key for h in self.logger.handlers):
            return
        handler = factory()
        handler.setFormatter(logging.Formatter(_FORMAT))
        setattr(handler, "_pyapihelper_key", key)
        self.logger.addHandler(handler)

    def log_request(
        self,
        method: str,
        path: str,
        status_code: int,
        duration_ms: Optional[float] = None,
    ) -> None:
        """Log one request. The query string is dropped as it may hold secrets."""
        if status_code >= 500:
            level = logging.ERROR
        elif status_code >= 400:
            level = logging.WARNING
        else:
            level = logging.INFO

        path = path.split("?", 1)[0]
        message = f"{_clean(method.upper())} {_clean(path)} -> {status_code}"
        if duration_ms is not None:
            message += f" ({duration_ms:.1f} ms)"
        self.logger.log(level, message)

    def log_error(self, error: BaseException, status_code: int = 500) -> None:
        """Log an exception.

        An ``APIError`` message is logged, as clients see it too. Other
        exception messages can hold passwords or tokens, so only the type and
        the stack locations are logged unless ``log_exception_messages`` is set.
        """
        # Imported here because exceptions.py imports this module.
        from .exceptions import APIError

        message = type(error).__name__
        if self.log_exception_messages or isinstance(error, APIError):
            message += f": {_clean(str(error))}"
        message += f" (status {status_code})"

        if status_code < 500:
            self.logger.warning(message)
            return

        for frame in traceback.extract_tb(error.__traceback__):
            message += f"\n  at {_clean(frame.filename)}:{frame.lineno} in {frame.name}"
        self.logger.error(message)
