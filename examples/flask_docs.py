"""API with Swagger docs. Run: pip install flask && python examples/flask_docs.py

Then open http://127.0.0.1:5000/docs
"""

from flask import Flask, request

from pyapihelper import (
    APIDocs,
    APIError,
    Field,
    RequestValidator,
    ResponseBuilder,
    handle_error,
)

order_validator = RequestValidator(
    {
        "customer": Field(
            dict,
            schema={"name": Field(str, min_length=2), "email": Field(str, email=True)},
        ),
        "items": Field(
            list,
            min_length=1,
            max_length=50,
            items=Field(
                dict,
                schema={"product": Field(str), "quantity": Field(int, min_value=1)},
            ),
        ),
    }
)

docs = APIDocs("Orders API", "1.0.0")
docs.add("post", "/orders", summary="Create an order", request=order_validator, status_code=201)

app = Flask(__name__)


@app.errorhandler(APIError)
def on_api_error(error):
    return handle_error(error)


@app.post("/orders")
def create_order():
    data = order_validator.validate(request.get_json(silent=True))
    return ResponseBuilder.created(data), 201


@app.get("/openapi.json")
def openapi_json():
    return docs.to_dict()


@app.get("/docs")
def swagger_ui():
    return docs.swagger_ui_html("/openapi.json")


if __name__ == "__main__":
    app.run(port=5000)
