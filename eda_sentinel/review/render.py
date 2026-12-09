"""Embed the review document and its assets into one offline HTML file."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

ASSET_DIR = Path(__file__).with_name("assets")
TEMPLATE = ASSET_DIR / "template.html"
STYLESHEET = ASSET_DIR / "app.css"
SCRIPT = ASSET_DIR / "app.js"
LOCALE = ASSET_DIR / "locale.json"
PLACEHOLDER = re.compile(r"\{\{(TITLE|CSS|DATA|JS)\}\}")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def embed_json(document: dict) -> str:
    """Serialize JSON without allowing data to terminate the script element."""
    text = json.dumps(document, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)
    return (text.replace("&", "\\u0026")
                .replace("<", "\\u003c")
                .replace(">", "\\u003e")
                .replace("\u2028", "\\u2028")
                .replace("\u2029", "\\u2029"))


def render_html(document: dict, title: str | None = None) -> str:
    task_id = document.get("task", {}).get("task_id", "review")
    run_id = document.get("run", {}).get("run_id", "run")
    heading = title or f"EDA Sentinel Review · {task_id} / {run_id}"
    stylesheet = _read(STYLESHEET).replace("</style", "<\\/style")
    catalog = embed_json(json.loads(_read(LOCALE)))
    script = f"const REVIEW_LOCALE = {catalog};\n" + _read(SCRIPT).replace("</script", "<\\/script")
    slots = {"TITLE": html.escape(heading), "CSS": stylesheet,
             "DATA": embed_json(document), "JS": script}
    return PLACEHOLDER.sub(lambda match: slots[match[1]], _read(TEMPLATE))
