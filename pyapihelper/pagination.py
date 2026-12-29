"""Standard API pagination."""

import base64
import hashlib
import hmac
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .exceptions import ValidationError
from .json_utils import from_json, to_json
from .response import ResponseBuilder

IntLike = Union[int, str]


def _positive_int(name: str, value: IntLike) -> int:
    try:
        if isinstance(value, (bool, float)):
            raise ValueError
        number = int(value)
    except (ValueError, TypeError):
        number = 0
    if number < 1:
        raise ValidationError(details={name: "must be a positive integer"})
    return number


def get_page_params(
    page: IntLike = 1, per_page: IntLike = 10, max_per_page: int = 100
) -> Tuple[int, int]:
    """Validate query parameters and return ``(page, per_page)``.

    Strings are accepted, as query parameters arrive that way. ``per_page``
    is capped at ``max_per_page``.
    """
    return (
        _positive_int("page", page),
        min(_positive_int("per_page", per_page), max_per_page),
    )


def build_meta(total: int, page: int, per_page: int) -> Dict[str, Any]:
    """Build pagination metadata. Use this when a database does the slicing."""
    total_pages = (total + per_page - 1) // per_page
    return {
        "page": page,
        "per_page": per_page,
        "total_items": total,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_prev": page > 1,
    }


def build_links(url: str, meta: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """Build ``self``, ``first``, ``prev``, ``next`` and ``last`` page links.

    Other query parameters in ``url`` are kept.
    """
    parts = urlsplit(url)
    kept = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key not in ("page", "per_page")
    ]

    def link(page: int) -> str:
        query = urlencode(kept + [("page", page), ("per_page", meta["per_page"])])
        return urlunsplit(parts._replace(query=query))

    page, last = meta["page"], max(meta["total_pages"], 1)
    return {
        "self": link(page),
        "first": link(1),
        "prev": link(min(page - 1, last)) if meta["has_prev"] else None,
        "next": link(page + 1) if meta["has_next"] else None,
        "last": link(last),
    }


def paginate_query(
    total: int,
    fetch: Callable[[int, int], Sequence[Any]],
    page: IntLike = 1,
    per_page: IntLike = 10,
    max_per_page: int = 100,
    message: str = "Success",
    url: Optional[str] = None,
) -> Dict[str, Any]:
    """Paginate a database query. Only the requested rows are loaded.

    ``fetch(offset, limit)`` returns the rows. It is not called for a page past
    the end, so a huge page number never reaches the database.
    """
    page, per_page = get_page_params(page, per_page, max_per_page)
    offset = (page - 1) * per_page
    rows = list(fetch(offset, per_page)) if offset < total else []
    meta = build_meta(total, page, per_page)
    if url is not None:
        meta["links"] = build_links(url, meta)
    return ResponseBuilder.success(data=rows, message=message, meta=meta)


def paginate(
    items: Sequence[Any],
    page: IntLike = 1,
    per_page: IntLike = 10,
    max_per_page: int = 100,
    message: str = "Success",
    url: Optional[str] = None,
) -> Dict[str, Any]:
    """Slice an in-memory sequence and return a standard success response.

    Pass the request ``url`` to add page links to the metadata.
    """
    return paginate_query(
        len(items),
        lambda offset, limit: items[offset : offset + limit],
        page,
        per_page,
        max_per_page,
        message,
        url,
    )


def _signature(payload: str, secret: str) -> str:
    if not secret:
        raise ValueError("a cursor secret is required")
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def encode_cursor(value: Any, secret: str) -> str:
    """Encode a position as a signed string. Clients can read it, not change it."""
    payload = base64.urlsafe_b64encode(to_json(value).encode()).decode()
    return f"{payload}.{_signature(payload, secret)}"


def decode_cursor(cursor: str, secret: str) -> Any:
    """Return the value from ``encode_cursor``, or raise ``ValidationError``."""
    payload, _, signature = str(cursor).partition(".")
    expected = _signature(payload, secret)
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        raise ValidationError(details={"cursor": "is invalid"})
    return from_json(base64.urlsafe_b64decode(payload))


def cursor_paginate(
    rows: Sequence[Any],
    per_page: int,
    key: Callable[[Any], Any],
    secret: str,
    message: str = "Success",
) -> Dict[str, Any]:
    """Build a cursor-paginated response, which stays fast on large tables.

    Fetch ``per_page + 1`` rows that come after the decoded cursor, ordered by
    a unique column. ``key(row)`` returns that column; it becomes the next
    cursor.
    """
    data = list(rows[:per_page])
    has_next = len(rows) > per_page
    meta = {
        "per_page": per_page,
        "has_next": has_next,
        "next_cursor": encode_cursor(key(data[-1]), secret) if has_next else None,
    }
    return ResponseBuilder.success(data=data, message=message, meta=meta)


def parse_sort(sort: Optional[str], allowed: Iterable[str]) -> List[Tuple[str, str]]:
    """Parse ``"-created,name"`` into ``[("created", "desc"), ("name", "asc")]``.

    Only names in ``allowed`` are accepted, so the result is safe to use when
    building a query.
    """
    permitted = set(allowed)
    result: List[Tuple[str, str]] = []
    for part in (sort or "").split(","):
        part = part.strip()
        if not part:
            continue
        name = part[1:] if part.startswith("-") else part
        if name not in permitted:
            raise ValidationError(
                details={"sort": f"can only use {sorted(permitted)}"}
            )
        result.append((name, "desc" if part.startswith("-") else "asc"))
    return result
