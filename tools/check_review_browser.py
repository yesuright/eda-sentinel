"""Drive offline review HTML in Chromium. Install Playwright only to rerun this QA."""

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


PANELS = ("overview", "intent", "timeline", "changes", "receipt")
LANGUAGES = ("zh-CN", "en")
WIDTHS = (1440, 1280, 820)
THEMES = ("dark", "light")
HAN = re.compile(r"[\u3400-\u9fff]")


def click_panel(page, panel):
    page.get_by_role("tab").and_(page.locator(f"[data-tab={panel}]")).click()
    expect(page.locator(f"#panel-{panel}")).to_be_visible()
    expect(page.locator("[data-tab][aria-selected=true]")).to_have_attribute("data-tab", panel)


def active_layout(page):
    geometry = page.evaluate("""() => {
      const nav = document.querySelector('.tabs');
      const active = nav.querySelector('[aria-selected=true]').getBoundingClientRect();
      const rail = nav.getBoundingClientRect();
      const language = document.querySelector('#language-select').getBoundingClientRect();
      const theme = document.querySelector('#theme-toggle').getBoundingClientRect();
      return {
        viewport: innerWidth, pageWidth: document.documentElement.scrollWidth,
        activeTabVisible: active.left >= rail.left - 1 && active.right <= rail.right + 1,
        adjacentControls: Math.abs(language.top - theme.top) < 4 && theme.left >= language.right,
      };
    }""")
    assert geometry["pageWidth"] <= geometry["viewport"] + 1, geometry
    assert geometry["activeTabVisible"] and geometry["adjacentControls"], geometry
    return geometry


def localized_labels(page, language):
    strings = page.locator("[data-i18n], [data-i18n-label], [data-i18n-placeholder]").evaluate_all(
        """nodes => nodes.map(node => node.hasAttribute('data-i18n') ? node.textContent :
          (node.getAttribute('aria-label') ?? node.getAttribute('placeholder')))""")
    strings.extend(page.locator(".seg button").all_text_contents())
    assert all(strings), strings
    assert all(bool(HAN.search(value)) == (language == "zh-CN") for value in strings), strings


def check_switch(page, copy_allowed):
    select = page.locator("#language-select")
    source = page.locator("#review-data").text_content()
    data = json.loads(source)
    click_panel(page, "changes")
    page.locator("#change-field").select_option("value")
    page.locator("#change-search").fill("R11")
    page.locator("#change-authorization [data-auth=APPROVED]").click()
    rows = page.locator("#change-list .chg-row")
    expect(rows).to_have_count(1)
    page.locator("#change-list .disclosure").click()
    drawer_hash = page.locator("#change-list .chg-detail:visible [data-reveal]").first
    drawer_hash.click()
    full = drawer_hash.get_attribute("data-reveal")
    page.locator("#theme-toggle").click()
    theme = page.locator("html").get_attribute("data-theme")
    select.select_option("zh-CN")
    expect(page.locator("html")).to_have_attribute("lang", "zh-CN")
    expect(page.locator("#tab-changes")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#change-field")).to_have_value("value")
    expect(page.locator("#change-field option:checked")).to_have_text("数值")
    expect(page.locator("#change-search")).to_have_value("R11")
    expect(page.locator("#change-authorization [data-auth=APPROVED]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#change-list .chg-row[data-auth=APPROVED]")).to_have_count(1)
    expect(page.locator("#change-list .disclosure")).to_have_attribute("aria-expanded", "true")
    expect(drawer_hash).to_have_attribute("aria-expanded", "true")
    expect(drawer_hash).to_have_attribute("title", "收起完整值")
    expect(drawer_hash.locator("..").locator(".hash-value")).to_have_text(full)
    expect(page.locator("html")).to_have_attribute("data-theme", theme)
    if copy_allowed:
        copy = drawer_hash.locator("..").locator("[data-copy]")
        copy.click()
        expect(copy).to_have_text("已复制", timeout=1200)
        assert page.evaluate("navigator.clipboard.readText()") == full
    click_panel(page, "receipt")
    page.locator(".raw-viewer summary").first.click()
    expect(page.locator(".raw-viewer").first).to_have_attribute("open", "")
    command = page.locator("#receipt-recheck .term").text_content()
    assert command == data["receipt"]["independent_recheck"]["display"]
    select.select_option("en")
    expect(page.locator("html")).to_have_attribute("lang", "en")
    expect(page.locator("#tab-receipt")).to_have_attribute("aria-selected", "true")
    expect(page.locator(".raw-viewer").first).to_have_attribute("open", "")
    assert page.locator("#review-data").text_content() == source
    assert page.locator("#receipt-recheck .term").text_content() == command
    assert json.loads(page.locator("#receipt-raw").text_content()) == data
    assert json.loads(page.locator("#receipt-stored-raw").text_content()) == data["receipt"]["stored"]["document"]
    assert json.loads(page.locator("#receipt-recomputed-raw").text_content()) == data["receipt"]["recomputed"]["document"]
    assert page.locator(".gate-word").all_text_contents() == ["BLOCK", "MATCH", "BLOCK"]
    click_panel(page, "changes")
    page.locator("#change-list [data-edge]").first.click()
    expect(page.locator("#edge-1")).to_be_focused()
    return {
        "selected_panel": True, "search_field_and_authorization": True, "theme": True,
        "drawers_and_details": True, "hash_expansion": True, "clipboard_readback": copy_allowed,
        "raw_json_and_command": True, "canonical_codes": True, "timeline_jump": True,
    }


def audit(args, result):
    demos = sorted(path for path in args.demos.glob("*.html") if path.name != "index.html")
    assert len(demos) == 10, demos
    args.shots.mkdir(parents=True, exist_ok=True)

    def capture(page, name, language, theme, panel, full=True):
        page.evaluate("window.scrollTo(0, 0)")
        path = args.shots / f"{name}.png"
        page.screenshot(path=path, full_page=full, animations="disabled")
        result["screenshots"].append({"file": path.name, "language": language, "theme": theme,
                                      "panel": panel, "width": page.viewport_size["width"],
                                      "height": page.viewport_size["height"], "full_page": full})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chrome)
        result["browser"] = f"Chromium {browser.version}"

        def open_context(width, theme, locale, permissions=()):
            context = browser.new_context(offline=True, locale=locale, color_scheme=theme,
                                          viewport={"width": width, "height": 1050},
                                          reduced_motion="reduce", permissions=list(permissions))
            page = context.new_page()
            page.on("pageerror", lambda err: result["errors"].append(str(err)))
            page.on("console", lambda msg: result["errors"].append(msg.text) if msg.type == "error" else None)
            page.on("request", lambda req: result["requests"].append(req.url)
                    if not req.url.startswith("file:") else None)
            page.on("dialog", lambda dialog: (result["errors"].append(dialog.message), dialog.dismiss()))
            return context, page

        def open_demo(page, path, language, query=""):
            page.goto(path.resolve().as_uri() + query, wait_until="load")
            expect(page.locator(".gate-word")).to_have_count(3, timeout=3000)
            expect(page.locator("html")).to_have_attribute("lang", language)
            expect(page.locator("#language-select")).to_have_value(language)
            assert page.evaluate("navigator.onLine") is False
            page.evaluate("document.fonts.ready.then(() => true)")

        for language in LANGUAGES:
            for theme in THEMES:
                for width in WIDTHS:
                    context, page = open_context(width, theme, language)
                    open_demo(page, args.demos / "B.html", language)
                    localized_labels(page, language)
                    for panel in PANELS:
                        click_panel(page, panel)
                        geometry = active_layout(page)
                        result["matrix"].append(dict(language=language, theme=theme, width=width, panel=panel, **geometry))
                        key = (width, theme, panel)
                        if ((width, theme) == (1440, "dark")
                                or key == (1280, "light", "timeline")
                                or key == (820, "light", "overview")):
                            capture(page, f"B-{panel}-{language}-{width}-{theme}", language, theme, panel)
                        if key == (1440, "dark", "overview"):
                            capture(page, f"B-overview-{language}-viewport", language, theme, panel, full=False)
                    context.close()

        for language in LANGUAGES:
            context, page = open_context(1440, "dark", "en" if language == "zh-CN" else "zh-CN")
            for path in demos:
                open_demo(page, path, language, "?lang=" + language)
                data = json.loads(page.locator("#review-data").text_content())
                overview = data["overview"]
                expected = [overview["overall"]["status"], data["receipt"]["verification"],
                            overview["working_project"]["overall"]["status"]]
                expect(page.locator(".gate-word")).to_have_text(expected)
                assert page.locator("#review-objective").text_content() == data["intent"]["objective"]
                if path.name.startswith("H-"):
                    assert "{{JS}}" in data["intent"]["objective"]
                    assert page.locator("script").count() == 2 and page.locator("img").count() == 0
                for panel in PANELS:
                    click_panel(page, panel)
                    if language == "zh-CN":
                        visible = page.locator(f"#panel-{panel}").inner_text()
                        assert "原始诊断：" not in visible, (path.name, panel)
                    if ((path.name.startswith("E-") and panel == "receipt")
                            or (path.name.startswith("F-") and panel == "overview")):
                        capture(page, f"{path.name[0]}-{panel}-{language}", language, "dark", panel)
                assert "原始诊断：" not in page.locator("#global-notices").inner_text()
                result["scenarios"].append({"id": path.stem, "language": language, "verdicts": expected,
                                            "panels_checked": list(PANELS)})
            context.close()

        context, page = open_context(1440, "dark", "fr-FR", ("clipboard-read", "clipboard-write"))
        open_demo(page, args.demos / "B.html", "en")
        result["manual_switch"] = check_switch(page, True)
        operation_text = page.locator("#timeline-edges .edge-counts").first
        expect(operation_text).to_contain_text("Changes: 2")
        page.locator("#language-select").select_option("zh-CN")
        expect(operation_text).to_contain_text("2 项变更")
        expect(page.locator("#q-unauthorized")).to_contain_text("1 项越权修改")
        expect(page.locator("#timeline-edges .gap-detail")).to_contain_text("遗漏了 1 项")
        result["dynamic_messages"] = True
        context.close()

        context, page = open_context(820, "light", "zh-CN")
        page.goto((args.demos / "index.html").resolve().as_uri())
        expect(page.locator("html")).to_have_attribute("lang", "zh-CN")
        expect(page.locator("a[href^='B.html']")).to_have_attribute("href", "B.html?lang=zh-CN")
        page.locator("#language-select").select_option("en")
        expect(page.locator("a[href^='B.html']")).to_have_attribute("href", "B.html?lang=en")
        page.locator("a[href^='B.html']").click()
        expect(page.locator("html")).to_have_attribute("lang", "en")
        result["localized_index"] = True
        context.close()
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--demos", type=Path, required=True)
    parser.add_argument("--shots", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = {"status": "FAIL", "transport": "file://, Chromium offline", "matrix": [], "scenarios": [],
              "screenshots": [], "errors": [], "requests": []}
    try:
        audit(args, result)
        assert len(result["matrix"]) == 60 and len(result["scenarios"]) == 20
        assert not result["errors"] and not result["requests"], result
        result["status"] = "PASS"
    finally:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"PASS {len(result['matrix'])} layouts, {len(result['scenarios'])} scenario-language pairs, "
          f"{len(result['screenshots'])} screenshots")


if __name__ == "__main__":
    main()
