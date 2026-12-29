import pytest

from pyapihelper import NotFoundError, ResponseBuilder, StatusManager, handle_error


def test_success_shape():
    assert ResponseBuilder.success({"id": 1}) == {
        "success": True,
        "status_code": 200,
        "message": "Success",
        "data": {"id": 1},
    }


def test_error_shape_has_default_code():
    assert ResponseBuilder.error("Missing", 404) == {
        "success": False,
        "status_code": 404,
        "message": "Missing",
        "error": {"code": "NOT_FOUND"},
    }


def test_status_code_must_match_response_kind():
    with pytest.raises(ValueError):
        ResponseBuilder.success(status_code=400)
    with pytest.raises(ValueError):
        ResponseBuilder.error(status_code=200)


def test_handle_api_error():
    body, status = handle_error(NotFoundError("User not found"))
    assert status == 404
    assert body["message"] == "User not found"


def test_unexpected_error_does_not_leak_details():
    body, status = handle_error(RuntimeError("db password is hunter2"))
    assert status == 500
    assert "hunter2" not in str(body)


def test_status_manager():
    assert StatusManager.phrase(201) == "Created"
    assert StatusManager.phrase(999) == "Unknown Status"
    assert not StatusManager.is_valid(999)
    assert StatusManager.is_error(503)
