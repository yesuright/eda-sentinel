"""Offline catalog and display/data boundary regressions."""

import copy
import json
import re
import unittest
from html.parser import HTMLParser

from eda_sentinel.review import render_html, validate_review
from eda_sentinel.review.render import ASSET_DIR
from tests.test_review import build_for_demo, embedded_document


class TemplateLabels(HTMLParser):
    def __init__(self):
        super().__init__()
        self.keys = set()

    def handle_starttag(self, tag, attrs):
        self.keys.update(value for name, value in attrs if name.startswith("data-i18n"))


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate translation key")
    return result


class ReviewLocalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = json.loads((ASSET_DIR / "locale.json").read_bytes(),
                                 object_pairs_hook=unique_object)

    def test_template_and_javascript_reference_only_translated_keys(self):
        markup = TemplateLabels()
        markup.feed((ASSET_DIR / "template.html").read_text(encoding="utf-8"))
        app = (ASSET_DIR / "app.js").read_text(encoding="utf-8")
        keys = {json.loads(quoted) for quoted in re.findall(r'\bt\(("(?:[^"\\]|\\.)*")', app)}
        fields = app.split("var FIELD_LABELS = {", 1)[1].split("};", 1)[0]
        keys.update(re.findall(r': "([^"]+)"', fields))
        self.assertEqual(keys | markup.keys, set(self.catalog["ui"]))
        for key, translation in self.catalog["ui"].items():
            with self.subTest(key=key):
                self.assertTrue(translation.strip())
                self.assertRegex(translation, r"[\u3400-\u9fff]")
                self.assertCountEqual(re.findall(r"\{\d+\}", key),
                                      re.findall(r"\{\d+\}", translation))

    def test_dynamic_evidence_messages_preserve_parameters(self):
        patterns = self.catalog["diagnostic_patterns"]
        fixtures = {
            "missing observation for sequence 17": "缺少序号 17 的观察记录",
            "observation observations/17.json is missing": "缺少观察记录 observations/17.json",
            "verified operation claims leave 5 observed change(s) undescribed and "
            "2 claimed change(s) unobserved": "已校验的操作声明遗漏了 5 项已观察变更，另有 2 项声明变更未观察到",
            "R99: footprint_ref is unobservable": "R99 的字段 footprint_ref 不可观察",
        }
        for source, expected in fixtures.items():
            with self.subTest(source=source):
                matches = [(re.fullmatch(expression, source), target) for expression, target in patterns]
                (match, target), = [(m, t) for m, t in matches if m]
                self.assertEqual(target.format(*match.groups()), expected)
        for key in ("PASS", "BLOCK", "UNKNOWN", "MISMATCH", "OPERATION", "INTERVAL"):
            en, zh = self.catalog["codes"][key]
            self.assertTrue(en)
            self.assertRegex(zh, r"[\u3400-\u9fff]")

    def test_rendering_embeds_the_catalog_and_preserves_review_data(self):
        document = build_for_demo("B")
        document["intent"]["objective"] = "Mixed 中文 · R11 · {{JS}} · </script>"
        original = copy.deepcopy(validate_review(document))
        html = render_html(document)
        match = re.search(r"const REVIEW_LOCALE = (.*);\n", html)
        self.assertEqual(json.loads(match[1]), self.catalog)
        self.assertEqual(embedded_document(html), original)
        self.assertEqual(document, original)
        self.assertEqual(html.count("<script"), 2)


if __name__ == "__main__":
    unittest.main()
