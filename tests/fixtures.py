"""Deterministic native EasyEDA fixtures for product tests.

The records use the public EPRJ3 text envelope: one JSON header and one JSON
payload per line.  Fixtures are synthetic; they never claim electrical validity.
"""

import json
import shutil
from pathlib import Path

from eda_sentinel.easyeda import native_paths
from eda_sentinel.model import canonical, identity, read_json, write_json

PROJECT = "FIXTURE"


def copy_project(source, target):
    for path in native_paths(source):
        destination = target / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)


def record(kind, value, key=None, ticket=1):
    header = {"type": kind, "ticket": ticket}
    if key is not None:
        header["id"] = key
    return canonical(header)[:-1] + b"||" + canonical(value)[:-1] + b"|\n"


def seed(folder, project=PROJECT, components=(("R11", "10k"), ("C11", "100nF"))):
    write_json(folder / "Fixture.eprj3", {"name": project, "format": "folder"})
    sch, pcb = folder / "Page.esch2", folder / "Board.epcb2"
    for path, kind in ((sch, "SCH_PAGE"), (pcb, "PCB")):
        rows = [record("DOCHEAD", {"docType": kind, "uuid": f"{project}-{kind}"})]
        for i, (ref, value) in enumerate(components, 1):
            key = f"p{i}"
            rows.append(record("COMPONENT", {"x": i * 100, "y": i * 200, "angle": 0,
                                             "layerId": 1, "locked": False}, key))
            attrs = {"Designator": ref}
            if kind == "SCH_PAGE":
                attrs.update(Value=value, Device=f"DEV-{ref}",
                             **{"Supplier Part": f"PART-{ref}"})
            else:
                attrs["Footprint"] = f"FP-{ref}"
            for name, value in attrs.items():
                rows.append(record("ATTR", {"parentId": key, "key": name, "value": value},
                                   f"{key}-{name}"))
            if kind == "PCB":
                for pad, net in enumerate(("SIGNAL", "GND"), 1):
                    pad_key = json.dumps(["PAD_NET", key, str(pad), f"e{pad}"],
                                         separators=(",", ":"))
                    rows.append(record("PAD_NET", {"padNet": net}, pad_key))
        path.write_bytes(b"".join(rows))


def edit(folder: Path, field, ref, value, pad="1"):
    names = {"value": "Value", "supplier_part": "Supplier Part", "footprint_ref": "Footprint",
             "device": "Device"}
    sch = field in {"value", "supplier_part", "device"}
    path, = folder.rglob("*.esch2" if sch else "*.epcb2")
    kind = "SCH_PAGE" if sch else "PCB"
    rows = []
    active = False
    for line in path.read_bytes().splitlines():
        if not line:
            continue
        outer, inner = line.split(b"||", 1)
        head, data = read_json(outer), read_json(inner.removesuffix(b"|") or b"null")
        if head["type"] == "DOCHEAD":
            active = data["docType"] == kind
        if active and data:
            rows.append((head, data))
    parent_records = [(head, row) for head, row in rows if head["type"] == "ATTR"
                      and row["key"] == "Designator" and row["value"] == ref]
    _, attr = max(parent_records, key=lambda pair: pair[0]["ticket"])
    parent = attr["parentId"]
    if field in names:
        candidates = [(head, row) for head, row in rows if head["type"] == "ATTR"
                      and row.get("parentId") == parent and row.get("key") == names[field]]
        prop = "value"
    elif field == "pad_net":
        candidates = [(head, row) for head, row in rows if head["type"] == "PAD_NET"
                      and read_json(head["id"])[1:3] == [parent, pad]]
        prop = "padNet"
    else:
        candidates = [(head, row) for head, row in rows if head["type"] == "COMPONENT"
                      and head["id"] == parent]
        prop = {"x_mil": "x", "y_mil": "y", "angle": "angle", "layer": "layerId",
                "locked": "locked"}[field]
    head, row = max(candidates, key=lambda pair: pair[0]["ticket"])
    row[prop] = value
    data = path.read_bytes().rstrip(b"\r\n")
    if not data.rsplit(b"\n", 1)[-1].partition(b"||")[2].endswith(b"|"):
        data += b"|"
    path.write_bytes(data + b"\n" + record(head["type"], row, head["id"],
                                            max(h["ticket"] for h, _ in rows) + 1))


def key(field, ref="R11", pad="1", namespace=PROJECT):
    doc = ("sch/" + namespace + "-SCH_PAGE" if field in ("value", "supplier_part", "device")
           else "pcb/" + namespace + "-PCB")
    return identity(doc, identity("pad", ref, pad) if field == "pad_net" else ref, field)


def add_save_noise(folder):
    path = folder / "Board.epcb2"
    content = path.read_bytes().replace(b'"uuid":', b'"updateTime":987,"uuid":', 1)
    path.write_bytes(content.replace(b"\n", b"\r\n"))


def tear(path):
    path.write_bytes(b"broken native evidence\n")
