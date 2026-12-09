# Offline review in Simplified Chinese and English

Open `review-demo/index.html` from a local checkout. The demo index and individual reports use the browser's preferred supported language. Chinese language preferences select Simplified Chinese. English is the fallback. The language selector next to the report's theme button overrides the initial language for the open report. Demo links from the index request the selected language with `?lang=zh-CN` or `?lang=en`.

The report localizes interface text, dynamic explanations, evidence gaps and controls. Engineering objectives and identifiers, native field names, hashes, independent recheck commands, raw JSON and canonical Core verdict codes retain their original values. Switching language preserves the selected review panel, filters, theme and expanded evidence. Both language modes work directly from disk.

```sh
python -m tools.build_review_demos --work build/review-work --out build/review-demos --open
python -m unittest tests.test_review_locale -v
```

With Playwright and an installed Chromium browser, rerun the interaction and layout checks against the generated reports:

```sh
python -m tools.check_review_browser --chrome CHROMIUM_EXECUTABLE --demos build/review-demos/PREVIEW --shots build/review-shots --out build/review-browser.json
```

## 简体中文

从本地打开 `review-demo/index.html`。报告按浏览器语言偏好启动，工具栏内可手动切换语言和主题。切换后的筛选、证据展开与当前页签会保留。位号、原生字段、哈希、命令、原始 JSON 和核心判定码保持原值。通过上面的命令可重新生成全部场景并打开索引。

公开 Demo 使用模拟所有者信任锚点。实际审批须由所有者通过独立信任渠道提供锚点。 [Trust Model](TRUST_MODEL.md)
