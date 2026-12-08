"""Controlled EasyEDA Pro CLI adapter.  One open/invoke/close per design step."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .storage import WorkspaceError

DEFAULT_TIMEOUT = 60000


def cli_path():
    found = shutil.which("lceda-pro")
    if not found:
        raise WorkspaceError("lceda-pro CLI not found on PATH")
    return found


def _envelope(process):
    try:
        return json.loads(process.stdout.strip() or "null")
    except ValueError as exc:
        raise WorkspaceError("EasyEDA CLI returned a non-JSON envelope") from exc


def _safe_code(value):
    if not isinstance(value, str):
        return "UNCLASSIFIED"
    import re
    match = re.search(r"\b(?:[A-Z][A-Z0-9]*_)+[A-Z0-9]+\b", value)
    return match[0] if match else "UNCLASSIFIED"


class Session:
    def __init__(self, project_file: Path | None, headless=True):
        self.project_file = Path(project_file) if project_file is not None else None
        self.headless = headless
        self.session_id = None
        self.events = []

    def _call(self, label, args, timeout=45):
        try:
            process = subprocess.run([cli_path(), *args], capture_output=True, text=True,
                                     encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise WorkspaceError(f"{label}: CLI timeout") from exc
        envelope = _envelope(process)
        if not isinstance(envelope, dict):
            raise WorkspaceError(f"{label}: invalid CLI envelope")
        ok = envelope.get("ok") is True
        event = {"step": label, "ok": ok, "exit": process.returncode}
        if not ok:
            error = envelope.get("error") or {}
            event["code"] = _safe_code(error.get("code"))
            event["detail"] = _safe_code(error.get("message"))
        self.events.append(event)
        return event, envelope.get("value")

    def open(self):
        args = ["open", "--headless", "true" if self.headless else "false"]
        if self.project_file is not None:
            args.extend(["--path", str(self.project_file.resolve())])
        event, value = self._call("open", args, timeout=60)
        if not event["ok"] or not isinstance(value, dict) or not value.get("sessionId"):
            raise WorkspaceError("EasyEDA editor open failed")
        self.session_id = str(value["sessionId"])
        if self.project_file is not None:
            reported = Path(value.get("path", "")).resolve()
            if reported not in (self.project_file.resolve(),
                                (self.project_file.parent if self.project_file.is_file()
                                 else self.project_file).resolve()):
                self.close()
                raise WorkspaceError("EasyEDA editor opened an unexpected path")
        return self

    def invoke(self, code, timeout=DEFAULT_TIMEOUT, code_file=None):
        if self.session_id is None:
            raise WorkspaceError("editor session is not open")
        args = ["invoke", "--session", self.session_id, "--timeout", str(timeout)]
        temporary = None
        if code_file is not None:
            args.extend(["--code-file", str(code_file)])
        else:
            if len(code.encode("utf-8")) > 30000:
                handle, temporary = tempfile.mkstemp(suffix=".js", text=True)
                with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                    stream.write(code)
                args.extend(["--code-file", temporary])
            else:
                args.extend(["--code", code])
        try:
            event, value = self._call("invoke", args, timeout=timeout / 1000.0 + 20)
        finally:
            if temporary:
                Path(temporary).unlink(missing_ok=True)
        if not event["ok"]:
            raise WorkspaceError(f"EasyEDA invoke failed: {event.get('detail', 'UNCLASSIFIED')}")
        return value

    def close(self):
        if self.session_id is None:
            return
        try:
            self._call("close", ["session", "close", "--session", self.session_id,
                                 "--destroy", "true"], timeout=30)
        finally:
            self.session_id = None

    def __enter__(self):
        return self.open()

    def __exit__(self, *_):
        self.close()


def find_project_file(folder: Path):
    files = sorted(Path(folder).glob("*.eprj3"))
    if len(files) != 1:
        raise WorkspaceError("expected exactly one .eprj3 folder manifest")
    return files[0]


def identity_prefix(expected_name):
    return (
        "const EXPECTED_NAME = " + json.dumps(expected_name, ensure_ascii=False) + ";\n"
        "function __nameMatches(project) {\n"
        "  return [project?.name, project?.friendlyName].some(name =>\n"
        "    typeof name === 'string' && (name === EXPECTED_NAME || name.endsWith('/' + EXPECTED_NAME)));\n"
        "}\n"
        "let __project = null;\n"
        "for (let i = 0; i < 60; ++i) {\n"
        "  __project = await eda.dmt_Project.getCurrentProjectInfo();\n"
        "  if (__nameMatches(__project)) break;\n"
        "  await new Promise(resolve => setTimeout(resolve, 250));\n"
        "}\n"
        "if (!__nameMatches(__project)) throw new Error('TARGET_IDENTITY_MISMATCH');\n"
        "if (!await eda.dmt_Project.waitForReady(__project.uuid, 20000))"
        " throw new Error('PROJECT_READY_TIMEOUT');\n"
    )


def run_code(project_folder: Path, expected_name: str, code: str, timeout=DEFAULT_TIMEOUT):
    """Open a private session, run one checked script, close, and return its value."""
    project_file = find_project_file(project_folder)
    session = Session(project_file)
    try:
        session.open()
        return session.invoke(identity_prefix(expected_name) + code, timeout=timeout)
    finally:
        session.close()
