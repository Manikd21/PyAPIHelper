"""Run with: python examples/basic_usage.py"""

from pyapihelper import (
    APILogger,
    Field,
    NotFoundError,
    RequestValidator,
    ResponseBuilder,
    from_json,
    handle_error,
    paginate,
    to_json,
)

logger = APILogger(console=True)

user_validator = RequestValidator(
    {
        "name": Field(str, min_length=2),
        "email": Field(str, email=True),
    }
)

USERS = [{"id": i, "name": f"User {i}"} for i in range(1, 26)]


def create_user(raw_body):
    try:
        data = user_validator.validate(from_json(raw_body))
        return ResponseBuilder.created(data), 201
    except Exception as error:
        return handle_error(error, logger)


def get_user(user_id):
    try:
        for user in USERS:
            if user["id"] == user_id:
                return ResponseBuilder.success(user), 200
        raise NotFoundError("User not found")
    except Exception as error:
        return handle_error(error, logger)


def show(title, method, path, body, status):
    logger.log_request(method, path, status)
    print(f"\n--- {title} ---\n{to_json(body, indent=2)}")


if __name__ == "__main__":
    show("Create user", "POST", "/users",
         *create_user('{"name": "Asha", "email": "asha@example.com"}'))
    show("Invalid input", "POST", "/users", *create_user('{"name": "A"}'))
    show("Missing user", "GET", "/users/99", *get_user(99))
    show("Page 2", "GET", "/users", paginate(USERS, page=2, per_page=3), 200)
