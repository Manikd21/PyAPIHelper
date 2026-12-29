"""Generate OpenAPI 3.0 documentation from request validators.

Routes are registered with ``APIDocs.add``; nothing is discovered from a web
framework, so this works with any of them.
"""

import html
import json
import re
from typing import Any, Dict, Iterable, Optional

from .json_utils import to_json
from .status import StatusManager
from .validators import Field, RequestValidator

_TYPES = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
}
_LENGTH_KEYS = {
    str: ("minLength", "maxLength"),
    list: ("minItems", "maxItems"),
    dict: ("minProperties", "maxProperties"),
}
# Matches {id}, <id> and <int:id>.
_PATH_PARAM = re.compile(r"\{(\w+)\}|<(?:(\w+):)?(\w+)>")
_SWAGGER_UI = "https://unpkg.com/swagger-ui-dist@5"


def _object_schema(fields: Dict[str, Field], strict: bool) -> Dict[str, Any]:
    schema: Dict[str, Any] = {
        "type": "object",
        "properties": {name: field_schema(f, strict) for name, f in fields.items()},
    }
    required = [name for name, f in fields.items() if f.required]
    if required:
        schema["required"] = required
    if strict:
        schema["additionalProperties"] = False
    return schema


def field_schema(field: Field, strict: bool = False) -> Dict[str, Any]:
    """Describe one ``Field``. Custom ``validator`` functions are not described."""
    if field.schema is not None:
        schema = _object_schema(field.schema, strict)
    elif field.type in _TYPES:
        schema = {"type": _TYPES[field.type]}
    else:
        schema = {}

    if field.type is list:
        items = field.items
        schema["items"] = {} if items is None else field_schema(items, strict)

    if field.type in _LENGTH_KEYS:
        min_key, max_key = _LENGTH_KEYS[field.type]
        if field.min_length is not None:
            schema[min_key] = field.min_length
        if field.max_length is not None:
            schema[max_key] = field.max_length
    if field.min_value is not None:
        schema["minimum"] = field.min_value
    if field.max_value is not None:
        schema["maximum"] = field.max_value
    if field.pattern is not None:
        # Validation matches the whole value, so the documented pattern is anchored.
        schema["pattern"] = f"^(?:{field.pattern.pattern})$"
    if field.email:
        schema["format"] = "email"
    if field.choices is not None:
        schema["enum"] = field.choices + ([None] if field.nullable else [])
    if field.nullable:
        schema["nullable"] = True
    return schema


def _json_content(schema: Dict[str, Any]) -> Dict[str, Any]:
    return {"application/json": {"schema": schema}}


def _envelope(success: bool) -> Dict[str, Any]:
    properties: Dict[str, Any] = {
        "success": {"type": "boolean", "enum": [success]},
        "status_code": {"type": "integer"},
        "message": {"type": "string"},
    }
    if success:
        properties["data"] = {}
        properties["meta"] = {"type": "object"}
    else:
        properties["error"] = {
            "type": "object",
            "properties": {"code": {"type": "string"}, "details": {}},
        }
    return {"type": "object", "properties": properties}


class APIDocs:
    """Collect routes and produce an OpenAPI document and a Swagger UI page."""

    def __init__(self, title: str, version: str = "1.0.0", description: str = "") -> None:
        self.title = title
        self.version = version
        self.description = description
        self._paths: Dict[str, Dict[str, Any]] = {}

    def add(
        self,
        method: str,
        path: str,
        *,
        summary: str = "",
        request: Optional[RequestValidator] = None,
        status_code: int = 200,
        paginated: bool = False,
        errors: Iterable[int] = (),
    ) -> None:
        """Describe one route. ``errors`` lists extra statuses, such as 404."""
        parameters = []

        def replace(match: "re.Match[str]") -> str:
            name = match.group(1) or match.group(3)
            kind = "integer" if match.group(2) == "int" else "string"
            parameters.append(
                {"name": name, "in": "path", "required": True, "schema": {"type": kind}}
            )
            return "{" + name + "}"

        path = _PATH_PARAM.sub(replace, path)

        if paginated:
            for name, default in (("page", 1), ("per_page", 10)):
                schema = {"type": "integer", "minimum": 1, "default": default}
                parameters.append({"name": name, "in": "query", "schema": schema})

        responses = {
            str(status_code): {
                "description": StatusManager.phrase(status_code),
                "content": _json_content(_envelope(True)),
            }
        }
        error_codes = set(errors) | {500}
        if request is not None or paginated:
            error_codes.add(422)
        for code in sorted(error_codes):
            responses[str(code)] = {
                "description": StatusManager.phrase(code),
                "content": _json_content(_envelope(False)),
            }

        operation: Dict[str, Any] = {"responses": responses}
        if summary:
            operation["summary"] = summary
        if parameters:
            operation["parameters"] = parameters
        if request is not None:
            schema = _object_schema(request.schema, request.strict)
            operation["requestBody"] = {
                "required": True,
                "content": _json_content(schema),
            }
        self._paths.setdefault(path, {})[method.lower()] = operation

    def to_dict(self) -> Dict[str, Any]:
        """Return the OpenAPI document as JSON-safe data."""
        info = {"title": self.title, "version": self.version}
        if self.description:
            info["description"] = self.description
        document = {"openapi": "3.0.3", "info": info, "paths": self._paths}
        result: Dict[str, Any] = json.loads(to_json(document))
        return result

    def swagger_ui_html(self, spec_url: str = "/openapi.json") -> str:
        """Return an HTML page that shows the document in Swagger UI.

        The browser loads Swagger UI from unpkg.com, so it needs internet access.
        """
        url = json.dumps(spec_url).replace("<", "\\u003c")
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{html.escape(self.title)}</title>
<link rel="stylesheet" href="{_SWAGGER_UI}/swagger-ui.css">
</head>
<body>
<div id="swagger-ui"></div>
<script src="{_SWAGGER_UI}/swagger-ui-bundle.js"></script>
<script>SwaggerUIBundle({{url: {url}, dom_id: "#swagger-ui"}});</script>
</body>
</html>
"""
