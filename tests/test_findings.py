import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eda_sentinel.model import SemanticDelta, write_json
from tests import findings
from tests.expanded import build
from tests.fixtures import edit, key


class FindingPortabilityTests(unittest.TestCase):
    def test_f04_resolution_uses_posix_relative_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            evidence = root / "evidence/findings"
            build(evidence / "f04-b08",
                  [lambda p: edit(p, "x_mil", "R11", 180),
                   lambda p: edit(p, "x_mil", "R11", 100)],
                  scope_changes=(SemanticDelta(key("value"), "10k", "20k"),))
            write_json(evidence / "f04-b08_p1r1_receipt.json",
                       {"current": {"status": "PASS"}, "history": {"status": "BLOCK"}})
            with patch.multiple(findings, ROOT=root, FINDINGS=evidence):
                result = findings.f04()
            self.assertEqual(result["dossier"], "evidence/findings/f04-b08")
            self.assertEqual((result["p1r2"]["overall"], result["p1r2"]["exit_code"]),
                             ("BLOCK", 2))
