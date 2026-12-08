import json
import unittest
from dataclasses import asdict, replace

from eda_sentinel.engine import (assess_replay, audit, classify_replay, revisions_for,
                                 verify_trace)
from eda_sentinel.model import ProjectSnapshot, canonical, read_json
from tests.expanded import build
from tests.regressions import load_experiment
from tests.support import regression_evidence

EVIDENCE = regression_evidence()


class CoreTests(unittest.TestCase):
    def test_no_registry_or_anchor_means_no_exact_attribution(self):
        args = load_experiment(EVIDENCE / "B01")
        run, snapshots, operations, head = args[1], args[2], args[5], args[6]
        revisions = revisions_for(run, snapshots)
        self.assertEqual(verify_trace(run, revisions, operations, head), {})
        self.assertEqual(verify_trace(run, revisions, operations, None, []), {})
        self.assertEqual(list(verify_trace(run, revisions, operations, head, [])), [1])
        malformed = replace(operations[0],
                            claims=(replace(operations[0].claims[0], key="unparseable"),))
        invalid = audit(args[0], run, snapshots, args[3], args[4], [malformed],
                        malformed.entry_hash, [])
        self.assertEqual(invalid.current.status, "BLOCK")
        self.assertEqual(invalid.attribution[0].level, "INTERVAL")
        self.assertEqual(invalid.attribution[0].attributed_ops, ())

    def test_recovery_preserves_historical_violations_and_blocks_overall(self):
        receipt = audit(*load_experiment(EVIDENCE / "B08"))
        self.assertEqual(receipt.current.status, "PASS")
        self.assertEqual(receipt.history.status, "BLOCK")
        self.assertEqual(len(receipt.history.violations), 2)
        self.assertEqual(len({row.attributed_ops[0] for row in receipt.attribution}), 2)
        self.assertEqual(receipt.overall.status, "BLOCK")
        self.assertEqual(receipt.overall.exit_code, 2)
        self.assertTrue(receipt.overall.evidence_complete)

    def test_replay_retains_completeness_even_with_a_confirmed_violation(self):
        receipt = audit(*load_experiment(EVIDENCE / "C06"))
        self.assertEqual(receipt.current.status, "BLOCK")
        self.assertEqual(classify_replay(receipt, receipt), "UNKNOWN")
        self.assertEqual(receipt.overall.status, "BLOCK")

    def test_canonical_output_and_mandatory_completeness(self):
        self.assertEqual(canonical({"b": "\n", "a": "证据"}),
                         '{"a":"证据","b":"\\n"}\n'.encode("utf-8"))
        with self.assertRaises(ValueError):
            read_json(b'{"pass":false,"pass":true}')
        snapshot = load_experiment(EVIDENCE / "U01")[2][0]
        empty = replace(snapshot, unknown=(), uncertain_keys=())
        self.assertEqual(empty.semantic_hash, snapshot.semantic_hash)
        self.assertNotEqual(empty.snapshot_hash, snapshot.snapshot_hash)
        record = snapshot.record()
        del record["unknown"]
        with self.assertRaises(ValueError):
            ProjectSnapshot.decode(canonical(record))

    def test_wrong_actor_and_scope_pin_have_no_pass_path(self):
        for card in ("U05", "U06"):
            receipt = audit(*load_experiment(EVIDENCE / card))
            self.assertEqual(receipt.current.status, "UNKNOWN")
            self.assertEqual(receipt.overall.status, "UNKNOWN")
            self.assertEqual(receipt.overall.exit_code, 3)

    def test_replay_compares_semantic_state_not_only_verdicts(self):
        root = EVIDENCE / "_f05"
        from eda_sentinel.model import SemanticDelta
        from tests.fixtures import edit, key
        delta = SemanticDelta(key("value"), "10k", "20k")
        actual = audit(*_args(build(root / "actual", [lambda p: edit(p, "value", "R11", "20k")],
                                    scope_changes=(delta,), task_id="F05")))
        noop = audit(*_args(build(root / "noop", [None], scope_changes=(delta,),
                                  task_id="F05")))
        self.assertEqual((actual.current.status, actual.history.status),
                         (noop.current.status, noop.history.status))
        self.assertNotEqual(actual.semantic_hashes, noop.semantic_hashes)
        assessment = assess_replay(actual, noop)
        self.assertEqual(assessment.fidelity, "DIVERGED")
        self.assertTrue(assessment.authorization_equal)
        self.assertIn("SEMANTIC_STATE_DIVERGED", assessment.reasons)

    def test_operation_registry_collision_removes_exact_attribution(self):
        args = load_experiment(EVIDENCE / "A01")
        operation = args[5][0]
        collisions = audit(args[0], args[1], args[2], args[3], args[4], args[5],
                           args[6], [operation.operation_id])
        self.assertEqual(collisions.history.status, "UNKNOWN")
        self.assertEqual(collisions.current.status, "PASS")
        self.assertEqual(collisions.overall.status, "UNKNOWN")
        self.assertEqual(collisions.attribution, ())

    def test_receipt_envelope_round_trip_and_forgery(self):
        from eda_sentinel.cli import receipt_from_dict
        args = load_experiment(EVIDENCE / "A01")
        receipt = audit(*args)
        packed = canonical(asdict(receipt))
        self.assertEqual(canonical(asdict(receipt_from_dict(json.loads(packed)))), packed)
        self.assertTrue(receipt.overall.status == "PASS")
        forged = replace(receipt, overall=replace(receipt.overall, status="BLOCK",
                                                  exit_code=2))
        self.assertFalse(bytes(canonical(asdict(forged))) == packed)


def _args(folder):
    return load_experiment(folder)


if __name__ == "__main__":
    unittest.main()
