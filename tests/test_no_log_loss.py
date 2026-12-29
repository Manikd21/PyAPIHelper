import signal
import subprocess
import sys
import threading

import pytest

from pyapihelper import APILogger


def lines_in(folder):
    lines = []
    for file in folder.glob("api.log*"):
        if not file.name.endswith(".lock"):
            lines += file.read_text().splitlines()
    return lines


@pytest.mark.parametrize("background", [False, True])
def test_rotation_keeps_every_line_by_default(tmp_path, background):
    logger = APILogger(
        f"t.keep.{background}", log_file=str(tmp_path / "api.log"),
        max_bytes=300, background=background,
    )
    for i in range(200):
        logger.log_request("GET", "/x", 200, n=i)
    logger.close()
    assert len(lines_in(tmp_path)) == 200
    assert "n=0" in (tmp_path / "api.log.1").read_text()  # oldest has number 1


def test_backup_count_still_limits_files(tmp_path):
    logger = APILogger(
        "t.limit", log_file=str(tmp_path / "api.log"), max_bytes=300, backup_count=2
    )
    for i in range(200):
        logger.log_request("GET", "/x", 200)
    assert not (tmp_path / "api.log.3").exists()


def test_full_queue_waits_instead_of_dropping(monkeypatch):
    release, written = threading.Event(), []

    class Stream:
        def write(self, text):
            release.wait(5)
            written.append(text)

        def flush(self):
            pass

    monkeypatch.setattr(sys, "stderr", Stream())
    logger = APILogger("t.wait", console=True, background=True, queue_size=5)
    timer = threading.Timer(0.3, release.set)
    timer.start()
    for _ in range(50):
        logger.log_request("GET", "/x", 200)
    logger.close()
    assert "".join(written).count("GET /x") == 50
    assert logger.dropped == 0


def test_record_after_close_is_still_written(tmp_path):
    path = tmp_path / "api.log"
    logger = APILogger("t.late", log_file=str(path), background=True, queue_size=1)
    handler = logger.logger.handlers[0]
    handler.close()  # as at interpreter exit, while the handler stays attached
    for _ in range(3):
        logger.log_request("GET", "/x", 200)
    assert len(path.read_text().splitlines()) == 3


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="needs SIGKILL")
@pytest.mark.parametrize("options", ["", "max_bytes=300", "fsync=True",
                                     "fsync=True, max_bytes=300"])
def test_written_lines_survive_a_killed_process(tmp_path, options):
    code = (
        "import os, signal, sys; from pyapihelper import APILogger\n"
        f"log = APILogger('t.kill', log_file=sys.argv[1], {options})\n"
        "for i in range(200): log.log_request('GET', '/x', 200)\n"
        "os.kill(os.getpid(), signal.SIGKILL)\n"
    )
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path / "api.log")])
    assert result.returncode == -signal.SIGKILL
    assert len(lines_in(tmp_path)) == 200
