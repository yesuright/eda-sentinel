"""Strict validation for the versioned Review Data Contract.

The published JSON Schema is the machine-readable contract.  A small
standard-library validator supports the subset of JSON Schema used by that
document, so report generation and tests never depend on an external
package.  Semantic checks cover invariants the structural schema cannot.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REVIEW_SCHEMA = "eda-sentinel.review/1"
SCHEMA_PATH = Path(__file__).with_name("review.schema.json")
EXIT_CODES = {"PASS": 0, "BLOCK": 2, "UNKNOWN": 3}


class ReviewContractError(ValueError):
    """The review document does not satisfy the published contract."""


def _load_schema() -> dict:
    try:
        source = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # pragma: no cover - packaging failure
        raise ReviewContractError("review schema cannot be loaded") from exc
    if not isinstance(source, dict) or source.get("title") != "EDA Sentinel Review Data Contract":
        raise ReviewContractError("review schema is not the expected document")
    return source


SCHEMA = _load_schema()


def _resolve(reference: str) -> dict:
    prefix = "#/$defs/"
    if not isinstance(reference, str) or not reference.startswith(prefix):
        raise ReviewContractError(f"unsupported schema reference: {reference!r}")
    name = reference[len(prefix):]
    definitions = SCHEMA.get("$defs", {})
    if name not in definitions:
        raise ReviewContractError(f"unknown schema definition: {name}")
    return definitions[name]


def _matches_type(value, name: str) -> bool:
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    raise ReviewContractError(f"unsupported schema type: {name}")


def _validate(value, schema: dict, path: str) -> None:
    if not isinstance(schema, dict):
        raise ReviewContractError(f"{path}: schema node is not an object")
    if "$ref" in schema:
        _validate(value, _resolve(schema["$ref"]), path)
    if "oneOf" in schema:
        matches = 0
        errors = []
        for option in schema["oneOf"]:
            try:
                _validate(value, option, path)
            except ReviewContractError as exc:
                errors.append(str(exc))
            else:
                matches += 1
        if matches != 1:
            detail = "; ".join(errors[:3]) or "no option matched"
            raise ReviewContractError(f"{path}: expected exactly one schema option ({detail})")
    if "type" in schema:
        declared = schema["type"]
        names = declared if isinstance(declared, list) else [declared]
        if not any(_matches_type(value, name) for name in names):
            raise ReviewContractError(
                f"{path}: expected {'/'.join(names)}, got {type(value).__name__}")
    if "const" in schema and value != schema["const"]:
        raise ReviewContractError(f"{path}: expected constant {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        raise ReviewContractError(f"{path}: value {value!r} is not one of {schema['enum']!r}")
    if isinstance(value, str):
        if "pattern" in schema and re.fullmatch(schema["pattern"], value) is None:
            raise ReviewContractError(f"{path}: value does not match {schema['pattern']!r}")
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise ReviewContractError(f"{path}: string is shorter than {schema['minLength']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise ReviewContractError(f"{path}: value is below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise ReviewContractError(f"{path}: value is above {schema['maximum']}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                raise ReviewContractError(f"{path}: missing required key {key!r}")
        properties = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in properties:
                _validate(item, properties[key], f"{path}.{key}")
            elif additional is False:
                raise ReviewContractError(f"{path}: unexpected key {key!r}")
            elif isinstance(additional, dict):
                _validate(item, additional, f"{path}.{key}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise ReviewContractError(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise ReviewContractError(f"{path}: more than {schema['maxItems']} items")
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                _validate(item, items, f"{path}[{index}]")


def _check_overall(overall: dict, path: str) -> None:
    expected = EXIT_CODES.get(overall.get("status"))
    if expected is None:
        raise ReviewContractError(f"{path}: unknown overall status")
    if overall.get("exit_code") != expected:
        raise ReviewContractError(f"{path}: status and exit code disagree")


def validate_review(document: dict) -> dict:
    """Validate structure and semantic invariants, returning the document."""
    if not isinstance(document, dict):
        raise ReviewContractError("review document must be an object")
    _validate(document, SCHEMA, "$")
    if document["schema"] != REVIEW_SCHEMA:
        raise ReviewContractError("unexpected review contract version")
    overview = document["overview"]
    overall = overview["overall"]
    _check_overall(overall, "$.overview.overall")
    _check_overall(overview["working_project"]["overall"], "$.overview.working_project.overall")
    if overall["current_status"] != overview["current"]["status"]:
        raise ReviewContractError("overall current status differs from the current verdict")
    if overall["history_status"] != overview["history"]["status"]:
        raise ReviewContractError("overall history status differs from the history verdict")
    if overall["status"] == "PASS" and (overall["current_status"] != "PASS"
                                        or overall["history_status"] != "PASS"):
        raise ReviewContractError("an overall PASS cannot hide a non-PASS verdict")
    revisions = document["timeline"]["revisions"]
    edges = document["timeline"]["edges"]
    if len(edges) != len(revisions) - 1:
        raise ReviewContractError("timeline edges do not cover every revision edge")
    for index, edge in enumerate(edges, 1):
        if edge["index"] != index:
            raise ReviewContractError("timeline edge indexes are not contiguous")
        if edge["from"]["revision_id"] != revisions[index - 1]["revision_id"]:
            raise ReviewContractError("timeline edge does not start at the preceding revision")
        if edge["to"]["revision_id"] != revisions[index]["revision_id"]:
            raise ReviewContractError("timeline edge does not end at the following revision")
    identifiers = [change["id"] for change in document["changes"]]
    if len(set(identifiers)) != len(identifiers):
        raise ReviewContractError("change identifiers are not unique")
    approved_requires_trust = any(
        change["authorization"] == "APPROVED" for change in document["changes"])
    if approved_requires_trust and overview["scope_trust"]["state"] != "TRUSTED":
        raise ReviewContractError("an approved change requires a trusted approved scope")
    receipt = document["receipt"]
    if receipt["verification"] == "MATCH":
        stored = receipt["stored"]
        if not stored["available"] or stored["sha256"] != receipt["recomputed"]["sha256"]:
            raise ReviewContractError("a MATCH receipt must equal the recomputed digest")
    if receipt["verification"] in {"MATCH", "MISMATCH"} and not receipt["stored"]["available"]:
        raise ReviewContractError("a compared receipt must be available")
    if document["evidence"]["read_only"] is not True:
        raise ReviewContractError("review generation must be marked read-only")
    return document
