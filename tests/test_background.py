import logging
import subprocess
import sys
import threading
import time
from typing import List

import pytest
from pydantic import BaseModel, field_validator

from pyapihelper import APILogger, ValidationError, validate_model


class SlowStream:
    def __init__(self):
        self.text = ""
        self.release = threading.Event()

    def write(self, text):
        self.release.wait(5)
        self.text += text

    def flush(self):
        pass


def slow_logger(name, monkeypatch, **kwargs):
    stream = SlowStream()
    monkeypatch.setattr(sys, "stderr", stream)
    return APILogger(name, console=True, background=True, **kwargs), stream


def test_slow_output_does_not_block(monkeypatch):
    logger, stream = slow_logger("t.bg", monkeypatch)
    start = time.perf_counter()
    for _ in range(100):
        logger.log_request("GET", "/x", 200, user="asha")
    assert time.perf_counter() - start < 1
    stream.release.set()
    logger.close()
    assert stream.text.count("GET /x -> 200 user=asha") == 100


def test_full_queue_drops_and_counts(monkeypatch):
    logger, stream = slow_logger(
        "t.full", monkeypatch, queue_size=5, drop_when_full=True
    )
    for _ in range(50):
        logger.log_request("GET", "/x", 200)
    assert logger.dropped >= 40
    stream.release.set()
    logger.close()  # must not fail although the queue was full


def test_close_is_safe_to_repeat(tmp_path):
    logger = APILogger("t.close", log_file=str(tmp_path / "a.log"), background=True)
    logger.close()
    logger.close()
    assert not logging.getLogger("t.close").handlers


def test_queued_records_are_written_at_exit(tmp_path):
    path = tmp_path / "exit.log"
    code = (
        "import sys; from pyapihelper import APILogger\n"
        "log = APILogger('t.exit', log_file=sys.argv[1], background=True)\n"
        "for i in range(500): log.log_request('GET', '/x', 200)\n"
    )
    subprocess.run([sys.executable, "-c", code, str(path)], check=True)
    assert len(path.read_text().splitlines()) == 500


class User(BaseModel):
    name: str
    tags: List[int] = []

    @field_validator("name")
    @classmethod
    def not_admin(cls, value):
        if value == "admin":
            raise ValueError("is reserved")
        return value


def test_pydantic_model():
    assert validate_model(User, {"name": "Asha"}).name == "Asha"


@pytest.mark.parametrize(
    "data, field", [({}, "name"), ({"name": "a", "tags": ["x"]}, "tags[0]"),
                    ({"name": "admin"}, "name"), ([], "body")]
)
def test_pydantic_errors_use_our_format(data, field):
    with pytest.raises(ValidationError) as info:
        validate_model(User, data)
    assert field in info.value.details


def test_not_a_model():
    with pytest.raises(TypeError):
        validate_model(dict, {})
