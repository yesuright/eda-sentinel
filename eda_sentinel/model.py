"""Canonical contracts for scoped verification and operational receipts.

P1-R2 extends the P1-R1 contracts without changing the snapshot, scope or
trace identities.  Overall gate, task fulfillment and replay assessment are
independent records: a current PASS can never overwrite a historical BLOCK.
"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

VERDICT = ("PASS", "BLOCK", "UNKNOWN")
FIELDS = ("value", "supplier_part", "device", "footprint_ref", "x_mil", "y_mil",
          "angle", "layer", "locked", "pad_net", "inventory")
MISSING = None

EXIT_CODES = {"PASS": 0, "BLOCK": 2, "UNKNOWN": 3}
REPLAY_EXIT_CODES = {"MATCH": 0, "DIVERGED": 2, "UNKNOWN": 3}
FULFILLMENT = ("NOT_DECLARED", "FULFILLED", "UNFULFILLED", "UNKNOWN")
RECEIPT_SCHEMA = "eda-sentinel.receipt/2"


def canonical(value) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def raw_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(value))


def read_json(data):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key")
        return result

    def reject(token):
        raise ValueError(f"nonfinite JSON number: {token}")

    return json.loads(data, object_pairs_hook=unique, parse_constant=reject)


def read_json_file(path: Path):
    return read_json(Path(path).read_bytes())


def is_hash(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def identity(doc: str, obj: str, field: str) -> str:
    return canonical([doc, obj, field]).decode("utf-8").rstrip("\n")


def valid_identity(key: str) -> bool:
    if not isinstance(key, str):
        return False
    try:
        parts = read_json(key)
    except ValueError:
        return False
    return (isinstance(parts, list) and len(parts) == 3
            and all(isinstance(v, str) and v for v in parts)
            and parts[2] in FIELDS and key == identity(*parts))


@dataclass(frozen=True)
class Coverage:
    adapter: str
    fields: tuple[str, ...]
    boundary: str


EASYEDA = Coverage("easyeda-pro/eprj3-v1", FIELDS,
                   "single SCH_PAGE and PCB; declared native fields and document inventory")


@dataclass(frozen=True)
class ProjectSnapshot:
    project_id: str
    coverage: Coverage
    files: dict[str, str]
    observed: dict[str, str | bool]
    unknown: tuple[str, ...]
    uncertain_keys: tuple[str, ...] = ()
    comparable: bool = True

    @property
    def semantic_hash(self) -> str:
        return digest({"coverage": asdict(self.coverage), "observed": self.observed})

    def record(self) -> dict:
        return {**asdict(self), "schema": "eda-sentinel.snapshot/1",
                "semantic_hash": self.semantic_hash}

    @property
    def snapshot_hash(self) -> str:
        return digest(self.record())

    @classmethod
    def decode(cls, data: bytes):
        record = read_json(data)
        if not isinstance(record, dict) or set(record) != {
            "schema", "project_id", "coverage", "files", "observed", "unknown",
            "uncertain_keys", "comparable", "semantic_hash"
        } or record["schema"] != "eda-sentinel.snapshot/1":
            raise ValueError("invalid snapshot envelope")
        coverage = record["coverage"]
        if coverage != read_json(canonical(asdict(EASYEDA))):
            raise ValueError("unsupported coverage declaration")
        files, observed = record["files"], record["observed"]
        unknown, uncertain = record["unknown"], record["uncertain_keys"]
        if (not isinstance(record["project_id"], str) or not record["project_id"]
                or not isinstance(record["comparable"], bool)
                or not isinstance(files, dict) or not all(is_hash(x) for x in files.values())
                or not isinstance(observed, dict) or not all(
                    valid_identity(k) and type(v) in (str, bool) for k, v in observed.items())
                or not isinstance(unknown, list) or not isinstance(uncertain, list)
                or not all(isinstance(x, str) and x for x in unknown)
                or not all(isinstance(x, str) and valid_identity(x) and x not in observed
                           for x in uncertain)
                or unknown != sorted(set(unknown)) or uncertain != sorted(set(uncertain))
                or ((uncertain or not record["comparable"]) and not unknown)
                or (record["comparable"] and not files)):
            raise ValueError("invalid snapshot evidence")
        snapshot = cls(record["project_id"], EASYEDA, files, observed, tuple(unknown),
                       tuple(uncertain), record["comparable"])
        if snapshot.semantic_hash != record["semantic_hash"]:
            raise ValueError("semantic hash mismatch")
        return snapshot


@dataclass(frozen=True)
class SemanticDelta:
    key: str
    before: str | bool | None
    after: str | bool | None

    def matches(self, other) -> bool:
        return canonical(asdict(self)) == canonical(asdict(other))


@dataclass(frozen=True)
class DesignIntent:
    task_id: str
    project_id: str
    objective: str
    acceptance_fields: tuple[str, ...] = FIELDS


@dataclass(frozen=True)
class ApprovedScope:
    intent_hash: str
    baseline_hash: str
    approver: str
    changes: tuple[SemanticDelta, ...]


@dataclass(frozen=True)
class TaskRequirements:
    """Owner-registered postconditions.  Independent of the approved scope list."""

    intent_hash: str
    baseline_hash: str
    scope_hash: str
    approver: str
    required_changes: tuple[SemanticDelta, ...]


@dataclass(frozen=True)
class Run:
    run_id: str
    task_id: str
    executor: str


@dataclass(frozen=True)
class Revision:
    task_id: str
    run_id: str
    ordinal: int
    previous: str | None
    snapshot: ProjectSnapshot

    @property
    def revision_id(self) -> str:
        return digest({"task_id": self.task_id, "run_id": self.run_id,
                       "ordinal": self.ordinal, "previous": self.previous,
                       "snapshot_hash": self.snapshot.snapshot_hash})


@dataclass(frozen=True)
class AgentActionTrace:
    operation_id: str
    task_id: str
    run_id: str
    executor: str
    sequence: int
    previous: str | None
    before_revision: str
    after_revision: str
    before_snapshot: str
    after_snapshot: str
    action: str
    observed_result_hash: str
    claims: tuple[SemanticDelta, ...]

    @property
    def entry_hash(self) -> str:
        return digest(asdict(self))


@dataclass(frozen=True)
class PolicyVerdict:
    status: str
    violations: tuple[SemanticDelta, ...] = ()
    unknown: tuple[str, ...] = ()


@dataclass(frozen=True)
class RegressionAttribution:
    change: SemanticDelta | None
    level: str
    before_revision: str
    after_revision: str
    attributed_ops: tuple[str, ...] = ()


@dataclass(frozen=True)
class RequiredOutcome:
    change: SemanticDelta
    status: str
    observed: str | bool | None


@dataclass(frozen=True)
class TaskFulfillment:
    status: str
    required: tuple[RequiredOutcome, ...] = ()
    unknown: tuple[str, ...] = ()


@dataclass(frozen=True)
class OverallVerdict:
    status: str
    exit_code: int
    reasons: tuple[str, ...]
    current_status: str
    history_status: str
    evidence_complete: bool
    scope_verified: bool
    trace_verified: bool


@dataclass(frozen=True)
class DesignReceipt:
    schema: str
    task_id: str
    intent_hash: str
    run_id: str
    run_hash: str
    scope_hash: str | None
    requirements_hash: str | None
    revision_ids: tuple[str, ...]
    snapshot_hashes: tuple[str, ...]
    semantic_hashes: tuple[str, ...]
    trace_head: str | None
    trace_anchor: str | None
    trace_verified: bool
    current: PolicyVerdict
    history: PolicyVerdict
    attribution: tuple[RegressionAttribution, ...]
    localization: tuple[RegressionAttribution, ...]
    fulfillment: TaskFulfillment
    overall: OverallVerdict


@dataclass(frozen=True)
class ReplayAssessment:
    fidelity: str
    authorization_equal: bool | None
    fulfillment_equal: bool | None
    reference_authorization: tuple[str, str]
    candidate_authorization: tuple[str, str]
    reference_fulfillment: str
    candidate_fulfillment: str
    reasons: tuple[str, ...]
    first_divergent_revision: int | None = None
