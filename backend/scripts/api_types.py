"""Writes the types of the API for the web page, so that the two cannot drift apart.

``python -m scripts.api_types`` rewrites ``web/lib/schema.ts``. A test fails while that file is out of date.
"""

import base64
import json
import re
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from app.api.app import create_app
from app.core.settings import Settings

TARGET = Path(__file__).parents[2] / "web" / "lib" / "schema.ts"
_SIMPLE = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean", "null": "null"}


def written_type(schema: dict[str, Any]) -> str:
    match schema:
        case {"$ref": reference}:
            return name_of(reference.rsplit("/", 1)[-1])
        case {"const": value}:
            return json.dumps(value)
        case {"enum": values}:
            return " | ".join(json.dumps(value) for value in values)
        case {"anyOf": choices} | {"oneOf": choices}:
            return " | ".join(dict.fromkeys(written_type(choice) for choice in choices))
        case {"type": "array", "items": item}:
            inner = written_type(item)
            return f"({inner})[]" if "|" in inner else f"{inner}[]"
        case {"type": "object", "properties": _}:
            return members(schema)
        case {"type": "object", "additionalProperties": dict(value), **rest}:
            key = written_type(rest["propertyNames"]) if "propertyNames" in rest else "string"
            return f"Partial<Record<{key}, {written_type(value)}>>"
        case {"type": kind} if kind in _SIMPLE:
            return _SIMPLE[kind]
        case _:
            return "unknown"


def members(schema: dict[str, Any]) -> str:
    needed = schema.get("required", [])
    lines = [
        f"  {name}{'' if name in needed else '?'}: {written_type(value)}"
        for name, value in schema["properties"].items()
    ]
    return "\n".join(["{", *lines, "}"])


def name_of(component: str) -> str:
    return re.sub(r"\W", "_", component).removesuffix("_Output").replace("_Input", "Input")


def generated() -> str:
    key = SecretStr(base64.urlsafe_b64encode(bytes(32)).decode())
    settings = Settings(_env_file=None, database_password=SecretStr("-"), encryption_key=key)
    components = create_app(settings).openapi()["components"]["schemas"]
    types = [
        f"export type {name_of(name)} = {written_type(schema)}" for name, schema in sorted(components.items())
    ]
    return "\n\n".join(
        [
            "// Written by backend/scripts/api_types.py from the API itself. Do not change it by hand.",
            *types,
            "",
        ]
    )


if __name__ == "__main__":
    TARGET.write_text(generated(), encoding="utf-8", newline="\n")
    print(f"{TARGET.name} is up to date")
