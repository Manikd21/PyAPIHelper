import logging

from pyapihelper import APILogger


def _raise_with_secret():
    try:
        raise RuntimeError("password=hunter2")
    except RuntimeError as error:
        return error


def test_exception_messages_are_hidden_by_default(caplog):
    APILogger("t.errors").log_error(_raise_with_secret())
    assert "hunter2" not in caplog.text
    assert "RuntimeError" in caplog.text
    assert "_raise_with_secret" in caplog.text


def test_exception_messages_can_be_enabled(caplog):
    APILogger("t.verbose", log_exception_messages=True).log_error(_raise_with_secret())
    assert "hunter2" in caplog.text


def test_log_file(tmp_path):
    path = tmp_path / "api.log"
    logger = APILogger("t.file", log_file=str(path))
    logger.log_request("GET", "/x", 500)
    for handler in logger.logger.handlers:
        handler.close()
    assert "GET /x -> 500" in path.read_text()


def test_query_string_and_newlines_are_not_logged(caplog):
    with caplog.at_level(logging.INFO):
        APILogger("t.requests").log_request("get", "/a\nFAKE?token=secret", 200, 1.25)
    assert caplog.messages == ["GET /a\\nFAKE -> 200 (1.2 ms)"]


def test_handlers_are_not_duplicated():
    APILogger("t.handlers", console=True)
    APILogger("t.handlers", console=True)
    assert len(logging.getLogger("t.handlers").handlers) == 1
