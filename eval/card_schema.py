"""零依赖 JSON Schema 子集校验器（只支持本仓 schema 用到的关键字）。

支持：``$defs`` / ``$ref``（仅 ``#/$defs/<name>``）、``type``（含类型数组）、``enum``、``const``、
``required``、``properties``、``additionalProperties``（bool 或 schema）、``items``、``minItems``、
``maxItems``、``minimum``、``maximum``、``minLength``、``pattern``；``description`` / ``title`` 仅作注释。

遇到未支持的关键字会直接报错，避免 schema 悄悄超出校验能力。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SUPPORTED = {
    "$defs",
    "$ref",
    "type",
    "enum",
    "const",
    "required",
    "properties",
    "additionalProperties",
    "items",
    "minItems",
    "maxItems",
    "minimum",
    "maximum",
    "minLength",
    "pattern",
    "description",
    "title",
}

ANNOTATIONS = {"description", "title"}


def _is_type(value: Any, type_name: str) -> bool:
    if type_name == "object":
        return isinstance(value, dict)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "null":
        return value is None
    raise ValueError(f"schema 使用了未知的 type：{type_name!r}")


def validate(instance: Any, schema: dict[str, Any], path: str = "$", root: dict[str, Any] | None = None) -> list[str]:
    """返回错误列表；空列表表示通过。"""
    root = schema if root is None else root
    errors: list[str] = []

    unknown = set(schema) - SUPPORTED
    if unknown:
        errors.append(f"{path}: schema 使用了未支持的关键字 {sorted(unknown)}")

    types: list[str] = []
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(instance, t) for t in types):
            errors.append(f"{path}: 类型应为 {types}，实际 {type(instance).__name__}")
            return errors

    if "$ref" in schema:
        ref = schema["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/$defs/"):
            errors.append(f"{path}: 只支持 #/$defs/<name> 形式的 $ref，实际 {ref!r}")
            return errors
        name = ref.split("/")[-1]
        target = (root.get("$defs") or {}).get(name)
        if target is None:
            errors.append(f"{path}: $ref 指向不存在的定义 {name!r}")
            return errors
        if instance is None and "null" in types:
            return errors  # 显式允许 null 时不再按 $ref 校验
        return errors + validate(instance, target, path, root)

    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: 期望常量 {schema['const']!r}，实际 {instance!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: 取值 {instance!r} 不在允许集合 {schema['enum']} 内")

    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: 缺少必填字段 {key!r}")
        properties = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, value in instance.items():
            if key in properties:
                errors += validate(value, properties[key], f"{path}.{key}", root)
            elif additional is False:
                errors.append(f"{path}: 不允许的额外字段 {key!r}")
            elif isinstance(additional, dict):
                errors += validate(value, additional, f"{path}.{key}", root)

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: 数组长度 {len(instance)} 小于 minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: 数组长度 {len(instance)} 大于 maxItems {schema['maxItems']}")
        if "items" in schema:
            for index, item in enumerate(instance):
                errors += validate(item, schema["items"], f"{path}[{index}]", root)

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: 字符串长度 {len(instance)} 小于 minLength {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: 字符串 {instance!r} 不匹配 pattern {schema['pattern']!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: 值 {instance} 小于 minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: 值 {instance} 大于 maximum {schema['maximum']}")

    return errors


def load_schema(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate_card(card: Any, schema: dict[str, Any]) -> list[str]:
    return validate(card, schema)
