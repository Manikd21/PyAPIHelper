"""API with automatic Swagger docs. Run: pip install flask && python examples/flask_docs.py

Then open http://127.0.0.1:5000/docs
"""

from flask import Flask

from pyapihelper import APIDocs, Field, RequestValidator, ResponseBuilder
from pyapihelper.contrib.flask import init_app, json_response, validate_body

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

app = Flask(__name__)
init_app(app, docs=APIDocs("Orders API", "1.0.0"))


@app.post("/orders")
@validate_body(order_validator, status_code=201)
def create_order(data):
    """Create an order"""
    return json_response(ResponseBuilder.created(data))


if __name__ == "__main__":
    app.run(port=5000)
