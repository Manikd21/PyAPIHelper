"""Generate OpenAPI 3.1 documentation from validators and Pydantic models.

``APIDocs.add`` registers a route by hand and works with any framework. The
adapters also read routes from the application.
"""

import html
import json
import re
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional
from uuid import UUID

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
_FORMATS = {date: "date", datetime: "date-time", UUID: "uuid"}
_LENGTH_KEYS = {
    str: ("minLength", "maxLength"),
    list: ("minItems", "maxItems"),
    dict: ("minProperties", "maxProperties"),
}
# Matches {id}, <id> and <int:id>.
_PATH_PARAM = re.compile(r"\{(\w+)\}|<(?:(\w+)(?:\([^)]*\))?:)?(\w+)>")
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
    elif field.type in _FORMATS:
        schema = {"type": "string", "format": _FORMATS[field.type]}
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
    if field.type in (int, float):
        if field.min_value is not None:
            schema["minimum"] = field.min_value
        if field.max_value is not None:
            schema["maximum"] = field.max_value
    if field.has_default and not callable(field.default):
        schema["default"] = field.default
    if field.pattern is not None:
        # Validation matches the whole value, so the documented pattern is anchored.
        schema["pattern"] = f"^(?:{field.pattern.pattern})$"
    if field.email:
        schema["format"] = "email"
    if field.choices is not None:
        schema["enum"] = field.choices + ([None] if field.nullable else [])
    if field.nullable and "type" in schema:
        schema["type"] = [schema["type"], "null"]
    return schema


def _rename_refs(node: Any, names: Dict[str, str]) -> Any:
    if isinstance(node, dict):
        return {
            key: "#/components/schemas/" + names[value.rsplit("/", 1)[1]]
            if key == "$ref" and str(value).startswith("#/$defs/")
            else _rename_refs(value, names)
            for key, value in node.items()
        }
    if isinstance(node, list):
        return [_rename_refs(item, names) for item in node]
    return node


def hoist_definitions(
    schema: Dict[str, Any], components: Dict[str, Any]
) -> Dict[str, Any]:
    """Move a schema's ``$defs`` into ``components`` and fix the references.

    A different schema that already uses a name keeps it; the new one is numbered.
    """
    schema = dict(schema)
    definitions = schema.pop("$defs", {})
    names = {name: name for name in definitions}
    while True:
        renamed = {n: _rename_refs(d, names) for n, d in definitions.items()}
        clash = [
            n for n in definitions
            if names[n] in components and components[names[n]] != renamed[n]
        ]
        if not clash:
            break
        for name in clash:
            number = 2
            while f"{name}_{number}" in components:
                if components[f"{name}_{number}"] == renamed[name]:
                    break
                number += 1
            names[name] = f"{name}_{number}"
    for name, definition in renamed.items():
        components[names[name]] = definition
    result: Dict[str, Any] = _rename_refs(schema, names)
    return result


def body_schema(validator: Any, components: Dict[str, Any]) -> Dict[str, Any]:
    """Describe a ``RequestValidator`` or a Pydantic model."""
    if isinstance(validator, RequestValidator):
        return _object_schema(validator.schema, validator.strict)
    return hoist_definitions(validator.model_json_schema(), components)


def query_parameters(
    validator: Any, components: Dict[str, Any]
) -> List[Dict[str, Any]]:
    schema = body_schema(validator, components)
    if "$ref" in schema:  # a Pydantic model that refers to itself
        schema = components[schema["$ref"].rsplit("/", 1)[1]]
    required = schema.get("required", [])
    return [
        {"name": name, "in": "query", "required": name in required, "schema": prop}
        for name, prop in schema.get("properties", {}).items()
    ]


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
        self._schemas: Dict[str, Any] = {}

    def copy(self) -> "APIDocs":
        """A copy that can be extended without changing this one."""
        other = APIDocs(self.title, self.version, self.description)
        other._paths = {path: dict(ops) for path, ops in self._paths.items()}
        other._schemas = dict(self._schemas)
        return other

    def has(self, path: str, method: Optional[str] = None) -> bool:
        operations = self._paths.get(_PATH_PARAM.sub(
            lambda m: "{" + (m.group(1) or m.group(3)) + "}", path
        ), {})
        return bool(operations) if method is None else method.lower() in operations

    def add(
        self,
        method: str,
        path: str,
        *,
        summary: str = "",
        request: Any = None,
        status_code: int = 200,
        paginated: bool = False,
        query: Any = None,
        errors: Iterable[int] = (),
    ) -> None:
        """Describe one route. ``request`` and ``query`` take a
        ``RequestValidator`` or a Pydantic model. ``errors`` lists extra
        statuses, such as 404.
        """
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

        if query is not None:
            described = query_parameters(query, self._schemas)
            names = {p["name"] for p in described}
            parameters = [
                p for p in parameters if p["in"] != "query" or p["name"] not in names
            ] + described

        responses = {
            str(status_code): {
                "description": StatusManager.phrase(status_code),
                "content": _json_content(_envelope(True)),
            }
        }
        error_codes = set(errors) | {500}
        if request is not None or query is not None or paginated:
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
            schema = body_schema(request, self._schemas)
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
        document: Dict[str, Any] = {
            "openapi": "3.1.0", "info": info, "paths": self._paths
        }
        if self._schemas:
            document["components"] = {"schemas": self._schemas}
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
