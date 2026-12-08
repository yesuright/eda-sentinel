"""Conservative projection of a single-page, single-board native folder."""

from collections import Counter
from decimal import Decimal
from pathlib import Path

from .model import EASYEDA, ProjectSnapshot, canonical, identity, raw_hash, read_json

NATIVE = {".eprj3", ".esch2", ".epcb2", ".ecfg", ".epan2"}
KINDS = {".esch2": "SCH_PAGE", ".epcb2": "PCB"}
MAX_BYTES = 32 * 1024 * 1024


def native_paths(folder: Path):
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in NATIVE
                  and (p.is_file() or p.is_symlink()))


def _without_save_metadata(raw, suffix):
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    if suffix == ".eprj3":
        manifest = read_json(text)
        for key in ("updated_at", "ticket", "g_ticket"):
            manifest.pop(key, None)
        return canonical(manifest)
    if suffix not in {".esch2", ".epcb2", ".epan2"}:
        return text
    rows = []
    for line in text.split("\n"):
        if not line:
            continue
        header, separator, payload = line.partition("||")
        if not separator:
            raise ValueError("invalid native record")
        rows.append((read_json(header), read_json(payload.removesuffix("|") or "null")))
    counts = Counter((head["type"], head.get("id")) for head, _ in rows)
    for head, payload in rows:
        # Repeated records retain their tickets because precedence affects the design.
        if counts[head["type"], head.get("id")] == 1:
            head.pop("ticket", None)
        if head["type"] in {"DOCHEAD", "META"} and isinstance(payload, dict):
            payload.pop("updateTime", None)
    return canonical(rows)


def working_relationship(reference_dir, reference, working_dir, working):
    """Compare the actual native bytes, allowing only recognized save noise."""
    if (working_dir.is_symlink() or reference_dir.is_symlink()
            or not reference.comparable or not working.comparable
            or reference.unknown or working.unknown):
        return "UNVERIFIABLE"
    if reference.snapshot_hash == working.snapshot_hash:
        return "MATCH"
    if reference.semantic_hash != working.semantic_hash:
        return "SEMANTIC_DRIFT"
    if reference.files.keys() != working.files.keys():
        return "UNVERIFIABLE"
    try:
        for name, expected in reference.files.items():
            if expected == working.files[name]:
                continue
            left, right = reference_dir / name, working_dir / name
            with left.open("rb") as saved, right.open("rb") as current:
                before, after = saved.read(MAX_BYTES + 1), current.read(MAX_BYTES + 1)
            if (max(len(before), len(after)) > MAX_BYTES or raw_hash(before) != expected
                    or raw_hash(after) != working.files[name]
                    or _without_save_metadata(before, left.suffix.lower())
                    != _without_save_metadata(after, right.suffix.lower())):
                return "UNVERIFIABLE"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "UNVERIFIABLE"
    return "SAVE_NOISE"


def _document(raw: bytes, kind: str):
    document = None
    active = False
    winners = {}
    lines = raw.decode("utf-8-sig").split("\n")
    for index, line in enumerate(lines):
        line = line.rstrip("\r")
        if not line:
            continue
        head, sep, payload = line.partition("||")
        if not sep or (not payload.endswith("|") and any(lines[index + 1:])):
            raise ValueError("invalid record delimiter")
        head, payload = read_json(head), read_json(payload.removesuffix("|") or "null")
        if not isinstance(head, dict) or not isinstance(head.get("type"), str):
            raise ValueError("invalid record header")
        tag = head["type"]
        if tag == "DOCHEAD":
            if not isinstance(payload, dict) or not isinstance(payload.get("docType"), str):
                raise ValueError("invalid document header")
            if payload["docType"] in KINDS.values() and payload["docType"] != kind:
                raise ValueError("unexpected design document in native file")
            active = payload["docType"] == kind
            if active:
                if document is not None or not isinstance(payload.get("uuid"), str) or not payload["uuid"]:
                    raise ValueError("document identity ambiguous")
                document = payload["uuid"]
            continue
        if tag == "DELETE_DOC":
            raise ValueError("document deletion")
        if not active or tag not in {"ATTR", "COMPONENT", "PAD_NET"}:
            continue
        record_id, ticket = head.get("id"), head.get("ticket")
        if (not isinstance(record_id, str) or not record_id or type(ticket) is not int
                or ticket < 0 or (payload is not None and not isinstance(payload, dict))):
            raise ValueError("invalid tracked record")
        key = (tag, record_id)
        previous = winners.get(key)
        if previous is None or ticket > previous[0]:
            winners[key] = (ticket, payload)
        elif ticket == previous[0] and previous[1] != payload:
            raise ValueError("conflicting records with equal ticket")
    if document is None:
        raise ValueError("missing design document header")
    return document, {k: value for k, (_, value) in winners.items() if value is not None}


def _components(state):
    tracked = {"Designator", "Value", "Supplier Part", "Device", "Footprint"}
    components = {key: (row, {}) for (tag, key), row in state.items() if tag == "COMPONENT"}
    for (tag, _), row in state.items():
        if tag != "ATTR" or row.get("key") not in tracked:
            continue
        parent, name = row.get("parentId"), row["key"]
        if parent not in components:
            continue
        attrs = components[parent][1]
        if name in attrs:
            raise ValueError("duplicate tracked attribute")
        attrs[name] = row.get("value")
    result = {}
    for primitive, (row, attrs) in components.items():
        ref = attrs.get("Designator")
        if not isinstance(ref, str) or not ref:
            if isinstance(row.get("partId"), str) and row["partId"].startswith("pid"):
                # The native schematic stores a drawing-frame symbol as a COMPONENT.
                frame = row.get("attrs", {}).get("DeviceName", "")
                if isinstance(frame, str) and "Drawing-Symbol" in frame:
                    continue
            raise ValueError("component lacks designator")
        if ref in result:
            raise ValueError("ambiguous designator")
        result[ref] = (primitive, row, attrs)
    return result


def _number(value):
    if type(value) not in (int, float) or not (-1e9 <= value <= 1e9):
        return None
    number = Decimal(str(value))
    return format(number.normalize(), "f") if number else "0"


def project_snapshot(folder: Path, project_id: str) -> ProjectSnapshot:
    files, observed, unknown, uncertain = {}, {}, [], []
    comparable = True
    documents = {}
    manifests = []
    total_size = 0
    for path in native_paths(folder):
        relative = path.relative_to(folder).as_posix()
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
                raise ValueError("external native path")
            size = path.stat().st_size
            if total_size + size > MAX_BYTES:
                raise ValueError("native evidence limit exceeded")
            with path.open("rb") as stream:
                raw = stream.read(MAX_BYTES - total_size + 1)
            if total_size + len(raw) > MAX_BYTES:
                raise ValueError("native evidence limit exceeded")
            total_size += len(raw)
            files[relative] = raw_hash(raw)
            suffix = path.suffix.lower()
            if suffix == ".eprj3":
                manifest = read_json(raw)
                if not isinstance(manifest, dict) or manifest.get("format") != "folder":
                    raise ValueError("invalid folder manifest")
                manifests.append(manifest)
            if suffix in KINDS:
                kind = KINDS[suffix]
                uuid, state = _document(raw, kind)
                observed[identity("project", relative, "inventory")] = f"{kind}/{uuid}"
                documents.setdefault(kind, []).append((uuid, state))
        except (OSError, ValueError, TypeError, ArithmeticError) as exc:
            comparable = False
            reason = exc.args[0] if type(exc) is ValueError and type(exc.args[0]) is str else "unreadable native data"
            # JSON syntax diagnostics can include other input metadata. Keep the reason bounded.
            if type(exc) is not ValueError or len(reason) > 100:
                reason = "unreadable native data"
            unknown.append(f"{relative}: {reason}")
    if (len(manifests) != 1 or any(len(documents.get(k, [])) != 1 for k in KINDS.values())):
        comparable = False
        unknown.append("coverage requires one folder manifest, one schematic page and one PCB")

    def add(doc, obj, field, value):
        key = identity(doc, obj, field)
        if type(value) in (str, bool):
            observed[key] = value
        else:
            uncertain.append(key)
            unknown.append(f"{obj}: {field} is unobservable")

    if comparable:
        try:
            sch_uuid, sch_state = documents["SCH_PAGE"][0]
            pcb_uuid, pcb_state = documents["PCB"][0]
            sch = _components(sch_state)
            pcb = _components(pcb_state)
            if not sch or not pcb:
                raise ValueError("no components available")
            sch_doc, pcb_doc = "sch/" + sch_uuid, "pcb/" + pcb_uuid
            for ref, (_, _, attrs) in sch.items():
                add(sch_doc, ref, "value", attrs.get("Value"))
                supplier = attrs.get("Supplier Part")
                add(sch_doc, ref, "supplier_part", "" if supplier is None else supplier)
                add(sch_doc, ref, "device", attrs.get("Device"))
            for ref, (_, row, attrs) in pcb.items():
                add(pcb_doc, ref, "footprint_ref", attrs.get("Footprint") or None)
                for field, key in (("x_mil", "x"), ("y_mil", "y"), ("angle", "angle")):
                    add(pcb_doc, ref, field, _number(row.get(key)))
                layer = row.get("layerId")
                add(pcb_doc, ref, "layer", str(layer) if type(layer) in (int, str) else None)
                add(pcb_doc, ref, "locked", row.get("locked"))
            if sch.keys() != pcb.keys():
                unknown.append("schematic and PCB designator inventories differ")
            by_id = {item[0]: ref for ref, item in pcb.items()}
            pads = {}
            pad_counts = Counter()
            for (tag, key), row in pcb_state.items():
                if tag != "PAD_NET":
                    continue
                parts = read_json(key)
                if (not isinstance(parts, list) or len(parts) != 4 or parts[0] != "PAD_NET"
                        or not all(isinstance(part, str) and part for part in parts)):
                    raise ValueError("invalid pad identity")
                _, parent, number, _ = parts
                if parent not in by_id:
                    raise ValueError("unresolved pad parent")
                ref = by_id[parent]
                pad = (ref, number)
                net = row.get("padNet")
                if pad in pads and pads[pad] != net:
                    raise ValueError("conflicting pads share a number")
                pads[pad] = net
                pad_counts[ref] += 1
            for (ref, number), net in pads.items():
                add(pcb_doc, identity("pad", ref, number), "pad_net", net)
            for ref in sorted(pcb.keys() - pad_counts.keys()):
                unknown.append(f"{ref}: no pad-to-net records")
                comparable = False
        except (ValueError, TypeError, AttributeError):
            comparable = False
            unknown.append("component or pad identities cannot be resolved")
    return ProjectSnapshot(project_id, EASYEDA, files, observed, tuple(sorted(set(unknown))),
                           tuple(sorted(set(uncertain))), comparable)
