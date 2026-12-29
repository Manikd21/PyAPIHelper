"""Standard API pagination."""

from typing import Any, Dict, Sequence, Tuple, Union

from .exceptions import ValidationError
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


def paginate(
    items: Sequence[Any],
    page: IntLike = 1,
    per_page: IntLike = 10,
    max_per_page: int = 100,
    message: str = "Success",
) -> Dict[str, Any]:
    """Slice an in-memory sequence and return a standard success response."""
    page, per_page = get_page_params(page, per_page, max_per_page)
    start = (page - 1) * per_page
    return ResponseBuilder.success(
        data=list(items[start : start + per_page]),
        message=message,
        meta=build_meta(len(items), page, per_page),
    )
