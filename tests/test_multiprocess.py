import multiprocessing

import pytest

from pyapihelper import APILogger

WORKERS, EACH = 4, 500


def make_logger(path, background):
    return APILogger(
        "t.mp", log_file=path, max_bytes=4000, backup_count=1000, background=background
    )


def work(path, background, worker):
    logger = make_logger(path, background)  # reuses a handler inherited by fork
    for i in range(EACH):
        logger.log_request("GET", "/x", 200, uid=f"{worker}-{i}")


@pytest.mark.parametrize("background", [False, True])
@pytest.mark.parametrize("method", ["fork", "spawn"])
@pytest.mark.parametrize("created_before_start", [False, True])
def test_no_lines_are_lost(tmp_path, method, background, created_before_start):
    if method not in multiprocessing.get_all_start_methods():
        pytest.skip(f"{method} is not available here")
    path = str(tmp_path / "api.log")
    parent = make_logger(path, background) if created_before_start else None

    context = multiprocessing.get_context(method)
    workers = [
        context.Process(target=work, args=(path, background, n)) for n in range(WORKERS)
    ]
    for process in workers:
        process.start()
    for process in workers:
        process.join(60)
        assert process.exitcode == 0
    if parent is not None:
        parent.close()

    lines = []
    for file in tmp_path.glob("api.log*"):
        if not file.name.endswith(".lock"):
            lines += file.read_text().splitlines()
    assert len(lines) == WORKERS * EACH
    assert len({line.rsplit("uid=", 1)[1] for line in lines}) == WORKERS * EACH
