"""Logging for API requests and errors, built on the standard ``logging`` module."""

import atexit
import copy
import json
import logging
import logging.handlers
import os
import queue
import re
import sys
import traceback
import uuid
from contextvars import ContextVar, Token
from typing import IO, Any, Callable, Dict, Iterable, Optional, Sequence

_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

_REQUEST_ID: "ContextVar[Optional[str]]" = ContextVar("request_id", default=None)
_CONTEXT: "ContextVar[Optional[Dict[str, Any]]]" = ContextVar(
    "log_context", default=None
)
Processor = Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]
_SAFE_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
# A field is masked when its name contains one of these.
_SENSITIVE = (
    "password", "passwd", "secret", "token", "authorization", "cookie",
    "apikey", "api_key", "api-key", "credit_card", "card_number", "cvv",
)

# Libraries should stay silent until the application configures logging.
logging.getLogger("pyapihelper").addHandler(logging.NullHandler())


def _clean(value: str) -> str:
    """Escape line breaks and control characters to prevent forged log lines."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in str(value))


def get_request_id() -> Optional[str]:
    return _REQUEST_ID.get()


def set_request_id(value: Optional[str] = None) -> "Token[Optional[str]]":
    """Set the ID for the current request and return a token for resetting it.

    A client-supplied ``value`` is used only if it is short and plain,
    otherwise a new ID is generated.
    """
    if not value or not _SAFE_ID.fullmatch(value):
        value = uuid.uuid4().hex
    return _REQUEST_ID.set(value)


def reset_request_id(token: "Token[Optional[str]]") -> None:
    _REQUEST_ID.reset(token)


def bind_context(**fields: Any) -> "Token[Optional[Dict[str, Any]]]":
    """Add fields to every later record in the current request or task.

    The framework adapters clear them when the request ends. Elsewhere, pass
    the returned token to ``reset_context``.
    """
    return _CONTEXT.set({**(_CONTEXT.get() or {}), **fields})


def reset_context(token: "Token[Optional[Dict[str, Any]]]") -> None:
    _CONTEXT.reset(token)


def start_context() -> "Token[Optional[Dict[str, Any]]]":
    """Begin an empty context, for the start of a request."""
    return _CONTEXT.set(None)


def redact(data: Any, extra_keys: Iterable[str] = ()) -> Any:
    """Return a copy of ``data`` with passwords, tokens and the like masked.

    Matching is by key name. Secrets inside free text are not detected.
    """
    keys = _SENSITIVE + tuple(k.lower() for k in extra_keys)

    def walk(value: Any, depth: int) -> Any:
        if depth > 10:
            return "..."
        if isinstance(value, dict):
            return {
                k: "***" if any(s in str(k).lower() for s in keys)
                else walk(v, depth + 1)
                for k, v in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [walk(v, depth + 1) for v in value]
        return value

    return walk(data, 0)


class TextFormatter(logging.Formatter):
    """One readable line per record, with the request ID and extra fields."""

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        context: Dict[str, Any] = {}
        request_id = getattr(record, "request_id", None)
        if request_id:
            context["request_id"] = request_id
        context.update(getattr(record, "fields", {}))
        if not context:
            return line
        first, newline, rest = line.partition("\n")
        pairs = " ".join(f"{_clean(k)}={_clean(v)}" for k, v in context.items())
        return f"{first} {pairs}{newline}{rest}"


class JSONFormatter(logging.Formatter):
    """One JSON object per record, for log collection tools."""

    def format(self, record: logging.LogRecord) -> str:
        entry: Dict[str, Any] = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            entry["request_id"] = request_id
        if getattr(record, "fields", None):
            entry["fields"] = getattr(record, "fields")
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        # default=str: a log line must never fail because of an unusual value.
        return json.dumps(entry, default=str, ensure_ascii=False)


if sys.platform == "win32":
    import msvcrt

    def _lock(file: IO[bytes]) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)

    def _unlock(file: IO[bytes]) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(file: IO[bytes]) -> None:
        fcntl.flock(file, fcntl.LOCK_EX)

    def _unlock(file: IO[bytes]) -> None:
        fcntl.flock(file, fcntl.LOCK_UN)


class _SharedRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """Rotation that several processes can do on one file without losing lines.

    With ``backup_count=None`` no file is ever deleted: a full file is renamed
    to the next number, so a higher number is a newer file.

    Each record is written under a lock on ``<file>.lock``, and the file is
    opened afresh, so no process keeps writing to a file another one rotated.
    """

    def __init__(
        self,
        filename: str,
        max_bytes: int,
        backup_count: Optional[int],
        fsync: bool = False,
    ) -> None:
        super().__init__(
            filename,
            maxBytes=max_bytes,
            backupCount=backup_count or 0,
            encoding="utf-8",
            delay=True,
        )
        self.keep_all = backup_count is None
        self.fsync = fsync

    def doRollover(self) -> None:
        if not self.keep_all:
            super().doRollover()
            return
        if self.stream is not None:
            self.stream.close()
            self.stream = None
        folder, base = os.path.split(self.baseFilename)
        used = [
            int(name[len(base) + 1 :])
            for name in os.listdir(folder)
            if name.startswith(base + ".") and name[len(base) + 1 :].isdecimal()
        ]
        os.rename(self.baseFilename, f"{self.baseFilename}.{max(used, default=0) + 1}")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            with open(self.baseFilename + ".lock", "ab") as lock_file:
                _lock(lock_file)
                try:
                    super().emit(record)
                    if self.fsync and self.stream is not None:
                        os.fsync(self.stream.fileno())
                finally:
                    if self.stream is not None:
                        self.stream.close()
                        self.stream = None
                    _unlock(lock_file)
        except Exception:
            self.handleError(record)


class _DurableFileHandler(logging.FileHandler):
    """Ask the operating system to put every record on disk before continuing."""

    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        try:
            if self.stream is not None:
                os.fsync(self.stream.fileno())
        except OSError:
            self.handleError(record)


class _Listener(logging.handlers.QueueListener):
    def enqueue_sentinel(self) -> None:
        # Wait for room: the default fails if the queue is full at shutdown.
        self.queue.put(None)  # type: ignore[attr-defined]


class _BackgroundHandler(logging.handlers.QueueHandler):
    """Hand records to a thread, so a slow disk or console does not block requests.

    The queue is bounded. When it is full, the caller waits for room, so nothing
    is lost. With ``drop_when_full`` the record is dropped and counted instead.
    A forked process gets its own queue and thread on its first record.
    """

    def __init__(
        self, target: logging.Handler, max_size: int, drop_when_full: bool
    ) -> None:
        super().__init__(queue.Queue(max_size))
        self.drop_when_full = drop_when_full
        self.target = target
        self.max_size = max_size
        self.dropped = 0
        self._listener: Optional[_Listener] = None
        self._start()
        atexit.register(self.close)

    def _start(self) -> None:
        records: "queue.Queue[Any]" = queue.Queue(self.max_size)
        self.queue = records
        self._pid = os.getpid()
        self._listener = _Listener(records, self.target)
        self._listener.start()
        # multiprocessing workers exit without running atexit functions.
        if "multiprocessing" in sys.modules:
            from multiprocessing import util

            util.Finalize(None, self.close, exitpriority=10)

    def enqueue(self, record: logging.LogRecord) -> None:
        # Threads are not copied by fork. emit() holds the handler lock here.
        if self._listener is None:  # closed: nothing would empty the queue
            self.target.handle(record)
            return
        if os.getpid() != self._pid:
            self.dropped = 0
            self._start()
        if not self.drop_when_full:
            self.queue.put(record)  # type: ignore[attr-defined]
            return
        try:
            self.queue.put_nowait(record)
        except queue.Full:
            self.dropped += 1

    def close(self) -> None:
        """Write what is queued, then stop the thread."""
        listener, self._listener = self._listener, None
        # A thread started by a parent process cannot be stopped from here.
        if listener is not None and os.getpid() == self._pid:
            listener.stop()
            self.target.close()
        atexit.unregister(self.close)
        super().close()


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
        json_format: bool = False,
        max_bytes: int = 0,
        backup_count: Optional[int] = None,
        slow_ms: Optional[float] = None,
        redact_keys: Iterable[str] = (),
        background: bool = False,
        queue_size: int = 10_000,
        processors: Sequence[Processor] = (),
        drop_when_full: bool = False,
        fsync: bool = False,
    ) -> None:
        """``max_bytes`` rotates ``log_file``. Every old file is kept unless you
        set ``backup_count``, which deletes older ones. Watch the disk space.
        Several processes may share the file. Requests slower than ``slow_ms``
        are logged as warnings. ``redact_keys`` adds names to mask.

        ``background=True`` writes console and file output from a separate
        thread. Call ``close()`` to flush it; this also happens at normal exit.
        A killed process loses what is still queued. When ``queue_size`` records
        are waiting, logging waits too, unless ``drop_when_full`` is set.

        ``fsync=True`` puts every record of ``log_file`` on disk at once, which
        also covers a power cut, and is much slower.

        Each of ``processors`` receives a record's fields, with its ``event``
        message, and returns them, changed if wanted, or None to drop the record.
        """
        self.log_exception_messages = log_exception_messages
        self.slow_ms = slow_ms
        self.background = background
        self.queue_size = queue_size
        self.drop_when_full = drop_when_full
        self.processors = tuple(processors)
        self._bound: Dict[str, Any] = {}
        self.redact_keys = tuple(redact_keys)
        self._formatter = JSONFormatter() if json_format else TextFormatter(_FORMAT)
        self.logger = logging.getLogger(name)
        self.logger.setLevel(level)

        if console:
            self._add_handler("console", logging.StreamHandler)
        if log_file:
            self._add_handler(
                f"file:{log_file}",
                lambda: _SharedRotatingFileHandler(
                    log_file, max_bytes, backup_count, fsync
                )
                if max_bytes > 0
                else (_DurableFileHandler if fsync else logging.FileHandler)(
                    log_file, encoding="utf-8"
                ),
            )

    def _add_handler(self, key: str, factory: Callable[[], logging.Handler]) -> None:
        # Creating a second APILogger with the same name must not duplicate output.
        if any(getattr(h, "_pyapihelper_key", None) == key for h in self.logger.handlers):
            return
        handler = factory()
        handler.setFormatter(self._formatter)
        if self.background:
            handler = _BackgroundHandler(
                handler, self.queue_size, self.drop_when_full
            )
        setattr(handler, "_pyapihelper_key", key)
        self.logger.addHandler(handler)

    def bind(self, **fields: Any) -> "APILogger":
        """Return a logger that adds ``fields`` to every record it writes."""
        bound = copy.copy(self)
        bound._bound = {**self._bound, **fields}
        return bound

    def log(self, level: int, event: str, /, **fields: Any) -> None:
        """Log any event with structured fields."""
        self._log(level, _clean(event), fields)

    def debug(self, event: str, /, **fields: Any) -> None:
        self.log(logging.DEBUG, event, **fields)

    def info(self, event: str, /, **fields: Any) -> None:
        self.log(logging.INFO, event, **fields)

    def warning(self, event: str, /, **fields: Any) -> None:
        self.log(logging.WARNING, event, **fields)

    def error(self, event: str, /, **fields: Any) -> None:
        self.log(logging.ERROR, event, **fields)

    @property
    def dropped(self) -> int:
        """Records dropped with ``drop_when_full`` because the queue was full."""
        return sum(getattr(h, "dropped", 0) for h in self.logger.handlers)

    def close(self) -> None:
        """Flush and remove the handlers that ``APILogger`` added to this name."""
        for handler in list(self.logger.handlers):
            if hasattr(handler, "_pyapihelper_key"):
                self.logger.removeHandler(handler)
                handler.close()

    def log_request(
        self,
        method: str,
        path: str,
        status_code: int,
        duration_ms: Optional[float] = None,
        **fields: Any,
    ) -> None:
        """Log one request. The query string is dropped as it may hold secrets.

        Extra keyword arguments are logged with it, sensitive ones masked.
        """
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
            if self.slow_ms is not None and duration_ms >= self.slow_ms:
                message += " SLOW"
                level = max(level, logging.WARNING)
        self._log(level, message, fields)

    def _log(self, level: int, message: str, fields: Dict[str, Any]) -> None:
        if not self.logger.isEnabledFor(level):
            return
        data: Optional[Dict[str, Any]] = {
            **(_CONTEXT.get() or {}),
            **self._bound,
            **fields,
        }
        if self.processors:
            data = self._process(message, data or {})
            if data is None:
                return
            message = str(data.pop("event", message))
        self.logger.log(
            level,
            message,
            extra={
                "request_id": get_request_id(),
                "fields": redact(data, self.redact_keys),
            },
        )

    def _process(
        self, message: str, fields: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        data: Dict[str, Any] = {**fields, "event": message}
        for processor in self.processors:
            try:
                result = processor(dict(data))
            except Exception as error:  # logging must never break a request
                data["processor_error"] = type(error).__name__
                continue
            if result is None:
                return None
            data = result
        if "event" in data:
            data["event"] = _clean(str(data["event"]))
        return data

    def log_error(
        self, error: BaseException, status_code: int = 500, **fields: Any
    ) -> None:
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
            self._log(logging.WARNING, message, fields)
            return

        for frame in traceback.extract_tb(error.__traceback__):
            message += f"\n  at {_clean(frame.filename)}:{frame.lineno} in {frame.name}"
        self._log(logging.ERROR, message, fields)
