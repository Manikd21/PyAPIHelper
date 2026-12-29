"""Pagination against real databases.

SQLite always runs. PostgreSQL runs when PYAPIHELPER_TEST_POSTGRES holds a
connection URL.
"""

import os
import sqlite3

import pytest

from pyapihelper import (
    cursor_paginate,
    decode_cursor,
    from_json,
    paginate_query,
    parse_sort,
    to_json,
)

POSTGRES = os.environ.get("PYAPIHELPER_TEST_POSTGRES")


@pytest.fixture(params=["sqlite", "postgres"])
def db(request):
    """Return ``query(sql, params)``; ``?`` marks a parameter."""
    if request.param == "sqlite":
        connection = sqlite3.connect(":memory:")
        mark = "?"
    else:
        if not POSTGRES:
            pytest.skip("PYAPIHELPER_TEST_POSTGRES is not set")
        import psycopg

        connection = psycopg.connect(POSTGRES)
        mark = "%s"

    def query(sql, params=()):
        cursor = connection.cursor()
        cursor.execute(sql.replace("?", mark), params)
        return cursor.fetchall() if cursor.description else []

    # A temporary table disappears with the connection.
    query("CREATE TEMPORARY TABLE users (id INTEGER PRIMARY KEY, score INTEGER)")
    for i in range(1, 101):
        query("INSERT INTO users VALUES (?, ?)", (i, i % 3))
    yield query
    connection.close()


def count(db):
    return db("SELECT COUNT(*) FROM users")[0][0]


def test_offset_pagination_loads_one_page(db):
    def fetch(offset, limit):
        rows = db("SELECT id FROM users ORDER BY id LIMIT ? OFFSET ?", (limit, offset))
        assert len(rows) <= 10
        return [r[0] for r in rows]

    result = paginate_query(count(db), fetch, page=3)
    assert result["data"] == list(range(21, 31))
    assert result["meta"]["total_pages"] == 10
    assert paginate_query(count(db), fetch, page=10**30)["data"] == []


def cursor_page(db, cursor, insert_behind=False):
    after = decode_cursor(cursor, "s") if cursor else 0
    rows = db("SELECT id FROM users WHERE id > ? ORDER BY id LIMIT ?", (after, 8))
    return cursor_paginate([r[0] for r in rows], 7, lambda i: i, "s")


def test_cursor_pages_stay_stable_while_rows_change(db):
    seen, cursor = [], None
    while True:
        result = cursor_page(db, cursor)
        seen += result["data"]
        if len(seen) == 7:
            db("DELETE FROM users WHERE id = 1")  # offset paging would skip a row
        cursor = result["meta"]["next_cursor"]
        if cursor is None:
            break
    assert seen == list(range(1, 101))


def test_cursor_on_two_columns_with_ties(db):
    seen, cursor = [], None
    while True:
        score, last = decode_cursor(cursor, "s") if cursor else (-1, 0)
        rows = db(
            "SELECT score, id FROM users WHERE score > ? OR (score = ? AND id > ?) "
            "ORDER BY score, id LIMIT ?",
            (score, score, last, 10),
        )
        result = cursor_paginate(rows, 9, lambda r: list(r), "s")
        seen += [r[1] for r in result["data"]]
        cursor = result["meta"]["next_cursor"]
        if cursor is None:
            break
    assert sorted(seen) == list(range(1, 101))
    assert len(from_json(to_json(seen))) == 100


def test_parsed_sort_builds_a_query(db):
    order = ", ".join(
        f"{name} {direction}"
        for name, direction in parse_sort("-score,id", ["score", "id"])
    )
    assert db(f"SELECT id FROM users ORDER BY {order} LIMIT 2") == [(2,), (5,)]
