"""Whitelisted semantic operations on native EPRJ3 project folders.

This module is a deterministic adapter for project-owned fixtures and CI.  It is
not a general file editor and it does not drive EasyEDA.  Only two operations are
supported, only native design records inside the supplied project folder are
touched, and every write is validated by recomputing the semantic snapshot and
rolling back if any change other than the requested field appears.
"""

import math
import os
import re
from dataclasses import asdict
from pathlib import Path

from .easyeda import native_paths, project_snapshot
from .engine import diff
from .model import read_json
from .storage import WorkspaceError

DESIGNATOR = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
OPERATIONS = {"set_value", "move_pcb"}
MAX_VALUE = 128
POSITION_LIMIT = 1e9


def _designator(value):
    if not isinstance(value, str) or DESIGNATOR.fullmatch(value) is None:
        raise WorkspaceError("designator must be a short alphanumeric identifier")
    return value


def _value(value):
    if not isinstance(value, str) or not value or len(value) > MAX_VALUE:
        raise WorkspaceError("value must be a non-empty bounded string")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise WorkspaceError("value must not contain control characters")
    return value


def _position(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > POSITION_LIMIT:
        raise WorkspaceError(f"{name} must be a finite number within +/-1e9")
    return value


def _native_file(folder, suffix):
    files = [path for path in native_paths(folder) if path.suffix.lower() == suffix]
    if len(files) != 1:
        raise WorkspaceError(f"operation requires exactly one {suffix} file")
    path = files[0]
    if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
        raise WorkspaceError("operation refuses an external native path")
    return path


def _records(path):
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    lines = text.splitlines(keepends=True)
    records = []
    for line in lines:
        body = line.rstrip("\r\n")
        if not body:
            continue
        head, separator, payload = body.partition("||")
        if not separator or not payload.endswith("|"):
            raise WorkspaceError("invalid native record delimiter")
        try:
            header = read_json(head)
            data = read_json(payload[:-1] or "null")
        except ValueError as exc:
            raise WorkspaceError("invalid native record JSON") from exc
        if not isinstance(header, dict) or not isinstance(header.get("type"), str):
            raise WorkspaceError("invalid native record header")
        if data is not None and not isinstance(data, dict):
            raise WorkspaceError("invalid native record payload")
        records.append((header, data))
    return raw, records


def _state(records):
    state = {}
    for header, data in records:
        tag = header.get("type")
        if tag not in {"COMPONENT", "ATTR", "PAD_NET"}:
            continue
        record_id, ticket = header.get("id"), header.get("ticket")
        if (not isinstance(record_id, str) or not record_id or type(ticket) is not int
                or ticket < 0):
            raise WorkspaceError("invalid tracked native record")
        key = (tag, record_id)
        previous = state.get(key)
        if previous is None or ticket > previous[0]:
            state[key] = (ticket, data, header)
        elif ticket == previous[0] and data != previous[1]:
            raise WorkspaceError("conflicting native records share a ticket")
    return {key: value for key, value in state.items() if value[1] is not None}


def _component_id(state, designator):
    components = {record_id for (tag, record_id) in state if tag == "COMPONENT"}
    parents = set()
    for (tag, _record_id), (_ticket, data, _header) in state.items():
        if (tag == "ATTR" and data.get("key") == "Designator"
                and data.get("value") == designator
                and data.get("parentId") in components):
            parents.add(data["parentId"])
    if len(parents) != 1:
        raise WorkspaceError("designator is not uniquely resolvable in this document")
    return parents.pop()


def _attribute(state, component_id, key):
    matches = [
        (record_id, ticket, data, header)
        for (tag, record_id), (ticket, data, header) in state.items()
        if tag == "ATTR" and data.get("parentId") == component_id and data.get("key") == key
    ]
    if len(matches) != 1:
        raise WorkspaceError(f"attribute {key} is not uniquely resolvable")
    return matches[0]


def _write_atomic(path, data):
    temporary = path.with_name(path.name + ".sentinel-tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _append_record(path, raw, header, payload):
    header = dict(header)
    header["ticket"] = int(header["ticket"]) + 1
    header_text = _canonical_text(header)
    payload_text = _canonical_text(payload)
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    prefix = b"" if not raw or raw.endswith((b"\n", b"\r")) else newline
    line = prefix + header_text + b"||" + payload_text + b"|" + newline
    _write_atomic(path, raw + line)
    return header


def _canonical_text(value):
    import json
    return json.dumps(value, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"), sort_keys=True).encode("utf-8")


def _snapshot(folder):
    snapshot = project_snapshot(folder, "operation")
    if not snapshot.comparable or snapshot.unknown:
        raise WorkspaceError("native project is not comparable")
    return snapshot


def _exact(changes, allowed):
    observed = []
    for change in changes:
        try:
            _doc, obj, field = read_json(change.key)
        except ValueError as exc:
            raise WorkspaceError("cannot parse an observed change identity") from exc
        observed.append((field, obj))
    return sorted(observed) == sorted(allowed)


def apply_operation(folder, operation, designator, value=None, x_mil=None, y_mil=None):
    """Apply one whitelisted native operation and return its observation."""
    folder = Path(folder)
    if operation not in OPERATIONS:
        raise WorkspaceError("unsupported native operation")
    designator = _designator(designator)
    if operation == "set_value":
        value = _value(value)
        if x_mil is not None or y_mil is not None:
            raise WorkspaceError("set_value does not accept placement arguments")
        path = _native_file(folder, ".esch2")
    else:
        if value is not None:
            raise WorkspaceError("move_pcb does not accept a value argument")
        if x_mil is None and y_mil is None:
            raise WorkspaceError("move_pcb requires x_mil and/or y_mil")
        if x_mil is not None:
            x_mil = _position(x_mil, "x_mil")
        if y_mil is not None:
            y_mil = _position(y_mil, "y_mil")
        path = _native_file(folder, ".epcb2")
    raw, records = _records(path)
    state = _state(records)
    component_id = _component_id(state, designator)
    before = _snapshot(folder)
    relative = path.relative_to(folder).as_posix()

    if operation == "set_value":
        record_id, ticket, data, header = _attribute(state, component_id, "Value")
        previous = data.get("value")
        if previous == value:
            raise WorkspaceError("operation would not change the design")
        payload = dict(data)
        payload["value"] = value
        new_header = _append_record(path, raw, header, payload)
        allowed = [("value", designator)]
        observed = {"before": previous, "after": value}
        record = {"type": "ATTR", "id": record_id, "ticket": new_header["ticket"]}
    else:
        component = state.get(("COMPONENT", component_id))
        if component is None:
            raise WorkspaceError("component record is missing")
        _ticket, data, header = component
        payload = dict(data)
        previous = {"x_mil": data.get("x"), "y_mil": data.get("y")}
        if x_mil is not None:
            payload["x"] = x_mil
        if y_mil is not None:
            payload["y"] = y_mil
        if previous["x_mil"] == payload.get("x") and previous["y_mil"] == payload.get("y"):
            raise WorkspaceError("operation would not change the design")
        new_header = _append_record(path, raw, header, payload)
        allowed = [(field, designator) for field, key in
                   (("x_mil", "x"), ("y_mil", "y"))
                   if previous[field] != payload.get(key)]
        observed = {"before": previous,
                    "after": {"x_mil": payload.get("x"), "y_mil": payload.get("y")}}
        record = {"type": "COMPONENT", "id": component_id,
                  "ticket": new_header["ticket"]}

    try:
        after = _snapshot(folder)
        changes = diff(before, after)
    except (WorkspaceError, OSError, ValueError):
        _write_atomic(path, raw)
        raise
    if not _exact(changes, allowed):
        _write_atomic(path, raw)
        raise WorkspaceError("operation produced unexpected semantic changes")
    return {
        "schema": "eda-sentinel.native-operation/1",
        "operation": operation,
        "designator": designator,
        "file": relative,
        "before": observed["before"],
        "after": observed["after"],
        "changes": [asdict(change) for change in changes],
        "record": record,
        "adapter": "fixture-native/1",
        "before_snapshot_hash": before.snapshot_hash,
        "after_snapshot_hash": after.snapshot_hash,
    }
