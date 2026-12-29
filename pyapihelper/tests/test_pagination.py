import pytest

from pyapihelper import ValidationError, paginate


def test_middle_page():
    result = paginate(list(range(25)), page="2", per_page="10")
    assert result["data"] == list(range(10, 20))
    assert result["meta"] == {
        "page": 2,
        "per_page": 10,
        "total_items": 25,
        "total_pages": 3,
        "has_next": True,
        "has_prev": True,
    }


def test_page_past_the_end_is_empty():
    assert paginate([1, 2, 3], page=9)["data"] == []


def test_empty_list():
    assert paginate([])["meta"]["total_pages"] == 0


def test_per_page_is_capped():
    assert paginate(list(range(500)), per_page=1000)["meta"]["per_page"] == 100


@pytest.mark.parametrize("bad", [0, -1, "abc", None, 1.5, True])
def test_invalid_page(bad):
    with pytest.raises(ValidationError):
        paginate([1], page=bad)
