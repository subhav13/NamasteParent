"""Whether a body is what the published API file says it must be. Only what that file's parts use.

A keyword this does not know fails, so that nothing is waved through unread. An object's unknown
field fails too: that is how a misspelt field name is caught here and not on someone's credits.
"""

_TYPES = {"string": str, "integer": int, "boolean": bool, "object": dict, "array": list, "null": type(None)}
_KNOWN = {"type", "$ref", "anyOf", "required", "properties", "items", "additionalProperties",
          "minLength", "maxLength", "minimum", "maximum", "maxItems", "enum"}


def wrong(value, schema: dict, schemas: dict, at: str = "body") -> list[str]:
    """What is wrong with `value`, as sentences. An empty list means nothing."""
    unknown = set(schema) - _KNOWN
    if unknown:
        return [f"{at}: the check does not know {sorted(unknown)}"]
    if "$ref" in schema:
        return wrong(value, schemas[schema["$ref"]], schemas, at)
    if "anyOf" in schema:
        tried = [wrong(value, one, schemas, at) for one in schema["anyOf"]]
        return [] if not all(tried) else tried[0]
    kinds = schema.get("type")
    kinds = [kinds] if isinstance(kinds, str) else kinds or []
    if kinds and not any(isinstance(value, _TYPES[k]) and not (k == "integer" and isinstance(value, bool)) for k in kinds):
        return [f"{at}: not a {' or '.join(kinds)}"]
    problems = []
    if "enum" in schema and value not in schema["enum"]:
        problems.append(f"{at}: not one of {schema['enum']}")
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", len(value)):
            problems.append(f"{at}: {len(value)} characters")
    if isinstance(value, int):
        if not schema.get("minimum", value) <= value <= schema.get("maximum", value):
            problems.append(f"{at}: {value} is out of range")
    if isinstance(value, list):
        if len(value) > schema.get("maxItems", len(value)):
            problems.append(f"{at}: {len(value)} items")
        for number, item in enumerate(value):
            problems += wrong(item, schema.get("items", {}), schemas, f"{at}[{number}]")
    if isinstance(value, dict):
        fields, rest = schema.get("properties"), schema.get("additionalProperties")
        problems += [f"{at}: no {name}" for name in schema.get("required", []) if name not in value]
        for name, item in value.items():
            if fields and name in fields:
                problems += wrong(item, fields[name], schemas, f"{at}.{name}")
            elif isinstance(rest, dict):
                problems += wrong(item, rest, schemas, f"{at}.{name}")
            elif fields is not None:
                problems.append(f"{at}: there is no field {name}")
    return problems
