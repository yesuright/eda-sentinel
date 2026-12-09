(function () {
  "use strict";

  var data = JSON.parse(document.getElementById("review-data").textContent);

  var FIELD_LABELS = {
    value: "Value",
    supplier_part: "Supplier part",
    device: "Device",
    footprint_ref: "Footprint",
    x_mil: "X (mil)",
    y_mil: "Y (mil)",
    angle: "Angle",
    layer: "Layer",
    locked: "Locked",
    pad_net: "Pad net",
    inventory: "Inventory"
  };

  var TONES = {
    status: { PASS: "pass", BLOCK: "block", UNKNOWN: "unknown" },
    auth: { APPROVED: "pass", UNAUTHORIZED: "block", UNKNOWN: "unknown" },
    scope: { TRUSTED: "pass", UNTRUSTED: "block", NOT_SUPPLIED: "unknown" },
    trace: { VERIFIED: "pass", UNVERIFIED: "unknown", NOT_SUPPLIED: "unknown" },
    receipt: {
      MATCH: "pass", MISMATCH: "block", INVALID: "block",
      MISSING: "neutral", NOT_CHECKED: "unknown"
    },
    severity: { BLOCKING: "block", DEGRADED: "unknown", INFO: "info" },
    level: { OPERATION: "info", INTERVAL: "unknown", UNKNOWN: "neutral" },
    trust: {
      OWNER_PIN: "pass", LOCAL_WORKSPACE: "info",
      UNTRUSTED_HINT: "unknown", CALLER_SUPPLIED: "neutral"
    },
    fulfill: {
      FULFILLED: "pass", SATISFIED: "pass", UNFULFILLED: "block",
      UNSATISFIED: "block", UNKNOWN: "unknown", NOT_DECLARED: "neutral"
    },
    relation: {
      MATCH: "pass", SAVE_NOISE: "pass", SEMANTIC_DRIFT: "block",
      UNVERIFIABLE: "unknown", NOT_AVAILABLE: "unknown"
    }
  };

  var REVISION_LABELS = {};
  data.timeline.revisions.forEach(function (revision) {
    REVISION_LABELS[revision.revision_id] = revision.label;
  });

  var EDGE_BY_FROM = {};
  data.timeline.edges.forEach(function (edge) {
    EDGE_BY_FROM[edge.from.revision_id] = edge;
  });
  var GAP_ATTRIBUTIONS = new Map();
  data.receipt.recomputed.document.attribution.forEach(function (entry) {
    if (entry.change !== null) { return; }
    var entries = GAP_ATTRIBUTIONS.get(entry.after_revision) || [];
    entries.push(entry);
    GAP_ATTRIBUTIONS.set(entry.after_revision, entries);
  });

  /* ---------- DOM helpers ---------- */

  function $(id) { return document.getElementById(id); }

  function flatten(items) {
    var output = [];
    items.forEach(function (item) {
      if (Array.isArray(item)) { output = output.concat(flatten(item)); }
      else { output.push(item); }
    });
    return output;
  }

  function el(tag, attrs) {
    var node = document.createElement(tag);
    var children = Array.prototype.slice.call(arguments, 2);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value === null || value === undefined || value === false) { return; }
        if (key === "className") { node.className = value; }
        else if (key === "text") { node.textContent = value; }
        else if (key === "dataset") {
          Object.keys(value).forEach(function (name) { node.dataset[name] = value[name]; });
        }
        else if (key === "onClick") { node.addEventListener("click", value); }
        else if (value === true) { node.setAttribute(key, ""); }
        else { node.setAttribute(key, String(value)); }
      });
    }
    flatten(children).forEach(function (child) {
      if (child === null || child === undefined || child === false) { return; }
      node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return node;
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
    return node;
  }

  function text(value, fallback) {
    if (value === null || value === undefined || value === "") {
      return fallback === undefined ? "—" : fallback;
    }
    return String(value);
  }

  function valueText(value) {
    if (value === null || value === undefined) { return "—"; }
    if (value === true) { return "true"; }
    if (value === false) { return "false"; }
    return String(value);
  }

  function code(value) {
    return el("code", { className: "mono" }, valueText(value));
  }

  function faint(message) {
    return el("span", { className: "faint" }, message);
  }

  /* ---------- vocabulary ---------- */

  function tone(kind, value) {
    var map = TONES[kind] || {};
    return map[value] || "neutral";
  }

  function chip(label, toneName) {
    return el("span", { className: "badge badge--" + (toneName || "neutral") }, label);
  }

  function badge(value, kind) {
    if (value === null || value === undefined || value === "") { return chip("—", "neutral"); }
    return chip(String(value), tone(kind, value));
  }

  function boolChip(value, yesLabel, noLabel) {
    if (value === null || value === undefined) { return chip("不可用", "neutral"); }
    return chip(value ? (yesLabel || "是") : (noLabel || "否"), value ? "pass" : "neutral");
  }

  function shortHash(value) {
    return value ? String(value).slice(0, 12) + "…" : "不可用";
  }

  function hashChip(value) {
    if (!value) { return faint("不可用"); }
    var label = el("code", { className: "mono hash-value" }, shortHash(value));
    var copy = el("button", {
      type: "button", dataset: { copy: value }, text: "copy", title: "复制完整值 Copy full value"
    });
    var reveal = el("button", {
      type: "button", dataset: { reveal: value }, text: "show", title: "显示完整值 Show full value",
      "aria-expanded": "false"
    });
    return el("span", { className: "hash" }, label, copy, reveal);
  }

  function hashLine(label, value) {
    return el("div", { className: "hashline" },
      el("span", { className: "hashline-key" }, label), hashChip(value));
  }

  function revLabel(revisionId) {
    return REVISION_LABELS[revisionId] || (revisionId ? shortHash(revisionId) : "—");
  }

  function fieldLabel(field) {
    return FIELD_LABELS[field] || text(field);
  }

  function designatorLabel(change) {
    var designator = change.designator || change.object || "—";
    return change.pad ? designator + " · pad " + change.pad : designator;
  }

  function splitKey(key) {
    try {
      var parts = JSON.parse(key);
      if (Array.isArray(parts) && parts.length === 3) {
        if (parts[2] === "pad_net") {
          try {
            var pad = JSON.parse(parts[1]);
            if (Array.isArray(pad) && pad.length === 3 && pad[0] === "pad") {
              return { document: parts[0], object: pad[1], field: parts[2], designator: pad[1], pad: pad[2] };
            }
          } catch (ignored) { /* fall through to the generic shape */ }
        }
        return { document: parts[0], object: parts[1], field: parts[2], designator: parts[1], pad: null };
      }
    } catch (ignored) { /* key is not the expected JSON triple */ }
    return { document: null, object: null, field: null, designator: null, pad: null };
  }

  function deltaLabel(delta) {
    var parts = splitKey(delta.key);
    return (parts.designator || "?") + " · " + fieldLabel(parts.field) + ": " +
      valueText(delta.before) + " → " + valueText(delta.after);
  }

  /* ---------- primitives ---------- */

  function kv(label) {
    var children = Array.prototype.slice.call(arguments, 1);
    var value = el("span", { className: "kv-value" });
    flatten(children).forEach(function (child) {
      if (child === null || child === undefined || child === false) { return; }
      value.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return el("div", { className: "kv" }, el("span", { className: "kv-label" }, label), value);
  }

  function empty(message, toneName) {
    return el("p", { className: "empty" + (toneName ? " empty--" + toneName : "") }, message);
  }

  function bulletList(items) {
    return el("ul", { className: "bullets" },
      items.map(function (item) { return el("li", {}, item); }));
  }

  function subhead(label) {
    return el("h3", { className: "subhead" }, label);
  }

  function table(headers, rows, className) {
    var head = el("thead", {}, el("tr", {},
      headers.map(function (header) { return el("th", {}, header); })));
    return el("div", { className: "table-wrap" },
      el("table", { className: className || "" }, head, el("tbody", {}, rows)));
  }

  /* ---------- evidence components ---------- */

  function observationRef(ref) {
    var state = !ref.present ? chip("missing", "unknown")
      : (ref.matches ? chip("hash match", "pass") : chip("hash mismatch", "block"));
    return el("div", { className: "hashline" }, code(ref.path), state,
      ref.sha256 ? hashChip(ref.sha256) : null);
  }

  function evidencePanel(change) {
    var loc = change.localization;
    var identity = el("div", { className: "evidence-col" },
      subhead("身份 Identity"),
      kv("Change key", code(change.key)),
      kv("Change id", hashChip(change.id)),
      kv("Policy sources", change.policy_sources && change.policy_sources.length
        ? change.policy_sources.join(", ") : "none"));

    var attribution = el("div", { className: "evidence-col" },
      subhead("归因 Attribution"),
      kv("Level", loc ? badge(loc.level, "level") : faint("none")),
      kv("Revision 区间", loc
        ? revLabel(loc.before_revision) + " → " + revLabel(loc.after_revision) : "—"),
      kv("Attributed ops", loc && loc.attributed_ops.length
        ? loc.attributed_ops.map(function (id) { return el("div", {}, hashChip(id)); })
        : "none"));

    var evidence = el("div", { className: "evidence-col" },
      subhead("证据 Evidence"),
      kv("Snapshot hashes", change.evidence.snapshot_hashes.length
        ? change.evidence.snapshot_hashes.map(function (value) { return el("div", {}, hashChip(value)); })
        : "none"),
      kv("Operation ids", change.evidence.operation_ids.length
        ? change.evidence.operation_ids.map(function (value) { return el("div", {}, hashChip(value)); })
        : "none"),
      kv("Observation refs", change.evidence.observation_refs.length
        ? change.evidence.observation_refs.map(observationRef)
        : "none"));

    return el("div", { className: "evidence-grid" }, identity, attribution, evidence);
  }

  function localizationCell(change) {
    if (!change.localization) { return faint("无 none"); }
    var loc = change.localization;
    var index = loc.edge_index !== null && loc.edge_index !== undefined
      ? loc.edge_index : change.edge_index;
    return el("div", {},
      badge(loc.level, "level"),
      el("div", { className: "cell-sub" },
        revLabel(loc.before_revision) + " → " + revLabel(loc.after_revision)),
      index !== null && index !== undefined
        ? el("button", { type: "button", className: "link-button", dataset: { edge: String(index) } },
          "在 Timeline 中定位")
        : null);
  }

  function changeTable(changes, options) {
    options = options || {};
    if (!changes.length) {
      return empty(options.emptyMessage || "没有语义变化。", options.emptyTone);
    }
    var headers = ["对象 Designator", "字段 Field", "修改前 Before", "修改后 After",
      "授权 Authorization", "归因 Localization", "证据 Evidence"];
    if (options.fulfillment) { headers.push("要求 Requirement"); }
    var colCount = headers.length;

    var body = el("tbody", {});
    changes.forEach(function (change) {
      var detailRow = el("tr", { className: "chg-detail", hidden: true },
        el("td", { className: "detail-cell", colspan: String(colCount) }, evidencePanel(change)));
      var toggle = el("button", {
        type: "button", className: "disclosure", "aria-expanded": "false"
      }, change.evidence.operation_ids.length + " op · " +
        change.evidence.snapshot_hashes.length + " snap");
      toggle.addEventListener("click", function () {
        var opening = detailRow.hidden;
        detailRow.hidden = !opening;
        toggle.setAttribute("aria-expanded", opening ? "true" : "false");
        toggle.className = "disclosure" + (opening ? " is-open" : "");
      });

      var cells = [
        el("td", { className: "cell-strong" }, designatorLabel(change),
          el("div", { className: "cell-sub" }, text(change.document))),
        el("td", {}, fieldLabel(change.field),
          el("div", { className: "cell-sub" }, text(change.field))),
        el("td", { className: "diff-before" }, valueText(change.before)),
        el("td", { className: "diff-after" }, valueText(change.after)),
        el("td", {}, badge(change.authorization, "auth"),
          el("div", { className: "cell-sub" }, text(change.authorization_basis))),
        el("td", {}, localizationCell(change)),
        el("td", {}, toggle)
      ];
      if (options.fulfillment) {
        cells.push(el("td", {},
          change.fulfillment ? badge(change.fulfillment.status, "fulfill") : faint("—"),
          change.fulfillment
            ? el("div", { className: "cell-sub" }, "observed " + valueText(change.fulfillment.observed))
            : null));
      }
      body.appendChild(el("tr", {
        className: "chg-row", dataset: { auth: change.authorization || "UNKNOWN" }
      }, cells));
      body.appendChild(detailRow);
    });

    return el("div", { className: "table-wrap" },
      el("table", { className: "chg-table" },
        el("thead", {}, el("tr", {},
          headers.map(function (header) { return el("th", {}, header); }))),
        body));
  }

  function deltaTable(deltas) {
    if (!deltas || !deltas.length) { return empty("没有变化。"); }
    var rows = deltas.map(function (delta) {
      var parts = splitKey(delta.key);
      return el("tr", {},
        el("td", { className: "cell-strong" }, parts.designator || "—",
          el("div", { className: "cell-sub" }, text(parts.document))),
        el("td", {}, fieldLabel(parts.field),
          el("div", { className: "cell-sub" }, text(parts.field))),
        el("td", { className: "diff-before" }, valueText(delta.before)),
        el("td", { className: "diff-after" }, valueText(delta.after)));
    });
    return table(["对象 Designator", "字段 Field", "修改前 Before", "修改后 After"], rows);
  }

  function gapList(gaps) {
    if (!gaps.length) {
      return empty("Core Engine 未报告证据缺口。", "pass");
    }
    var list = el("div", { className: "gap-list" });
    gaps.forEach(function (gap) {
      list.appendChild(el("div", { className: "gap", dataset: { severity: gap.severity } },
        el("div", { className: "gap-head" },
          badge(gap.severity, "severity"),
          el("span", { className: "gap-code" }, gap.code),
          el("span", { className: "gap-source" }, gap.source)),
        el("div", { className: "gap-detail" }, gap.detail)));
    });
    return list;
  }

  function operationCard(operation) {
    var details = el("details", { className: "op" });
    details.appendChild(el("summary", {},
      el("span", { className: "op-seq" }, "#" + operation.sequence),
      el("span", { className: "op-action" }, operation.action),
      chip(operation.verified ? "verified" : "unverified", operation.verified ? "pass" : "unknown"),
      chip(operation.usable ? "usable" : "unusable", operation.usable ? "info" : "unknown"),
      el("span", { className: "op-exec" }, operation.executor)));

    var body = el("div", { className: "op-body" });
    body.appendChild(kv("Operation id", hashChip(operation.operation_id)));
    body.appendChild(kv("Revision edge",
      revLabel(operation.before_revision) + " → " + revLabel(operation.after_revision)));
    body.appendChild(kv("Snapshots",
      hashChip(operation.before_snapshot), " → ", hashChip(operation.after_snapshot)));
    body.appendChild(kv("Entry hash", hashChip(operation.entry_hash)));
    body.appendChild(kv("Observed result", hashChip(operation.observed_result_hash)));
    body.appendChild(kv("Observation", operation.observation.present
      ? el("span", {}, hashChip(operation.observation.sha256), " ", code(operation.observation.path),
        " ", operation.observation.matches ? chip("hash match", "pass") : chip("hash mismatch", "block"))
      : el("span", {}, chip("missing", "unknown"), " ", code(operation.observation.path))));
    body.appendChild(kv("Verification", text(operation.verification_note)));
    body.appendChild(kv("Source", code(operation.source)));
    if (operation.claims.length) {
      var claims = el("div", { className: "op-claims" });
      operation.claims.forEach(function (claim) {
        claims.appendChild(el("div", { className: "op-claim" }, deltaLabel(claim)));
      });
      body.appendChild(kv("Claims", claims));
    } else {
      body.appendChild(kv("Claims", "none"));
    }
    details.appendChild(body);
    return details;
  }

  function searchableChange(change) {
    var level = change.localization ? change.localization.level : "";
    var ops = change.localization ? change.localization.attributed_ops.join(" ") : "";
    return [change.designator, change.object, change.field, change.key, change.before, change.after,
      change.authorization, change.authorization_basis, level, ops].join(" ").toLowerCase();
  }

  function searchableOperation(operation) {
    return [operation.action, operation.operation_id, operation.executor,
      operation.verification_note, operation.sequence].join(" ").toLowerCase();
  }

  /* ---------- gate board & signals ---------- */

  function gate(o) {
    var node = el("article", { className: "gate", dataset: { tone: o.tone } });
    node.appendChild(el("div", { className: "gate-head" },
      el("span", { className: "gate-kicker" }, o.kicker),
      el("span", { className: "gate-scope" }, o.scope)));
    var status = el("div", { className: "gate-status" },
      el("span", { className: "gate-word" }, o.word));
    if (o.exit !== null && o.exit !== undefined) {
      status.appendChild(el("span", { className: "gate-exit" }, "exit " + o.exit));
    }
    node.appendChild(status);

    var lines = el("div", { className: "gate-lines" });
    (o.lines || []).forEach(function (line) {
      if (line === null || line === undefined) { return; }
      lines.appendChild(line instanceof Node ? line : el("div", {}, line));
    });
    node.appendChild(lines);

    if (o.subs && o.subs.length) {
      var sub = el("div", { className: "gate-sub" });
      o.subs.forEach(function (item) {
        if (item === null || item === undefined) { return; }
        sub.appendChild(item instanceof Node ? item : el("span", { className: "gate-sub-label" }, item));
      });
      node.appendChild(sub);
    }
    return node;
  }

  function renderGateBoard() {
    var overview = data.overview;
    var overall = overview.overall;
    var working = overview.working_project;
    var receipt = data.receipt;
    var row = clear($("verdict-row"));

    row.appendChild(gate({
      kicker: "历史回执 Historical Receipt",
      scope: "Overall · Core 复算 · 冻结 Revision",
      tone: tone("status", overall.status),
      word: overall.status,
      exit: overall.exit_code,
      lines: [
        el("div", { className: "chips" }, overall.reasons.map(function (reason) {
          return el("span", { className: "gate-reason" }, reason);
        })),
        el("div", { className: "chips" },
          chip("evidence " + (overall.evidence_complete ? "complete" : "incomplete"),
            overall.evidence_complete ? "pass" : "unknown"),
          chip("scope " + (overall.scope_verified ? "verified" : "unverified"),
            overall.scope_verified ? "pass" : "unknown"),
          chip("trace " + (overall.trace_verified ? "verified" : "unverified"),
            overall.trace_verified ? "pass" : "unknown"))
      ],
      subs: ["Current", badge(overview.current.status, "status"),
        "Historical", badge(overview.history.status, "status"),
        "Fulfillment", badge(overview.task_fulfillment.status, "fulfill")]
    }));

    row.appendChild(gate({
      kicker: "已存回执 Stored Receipt",
      scope: "外部声明 · 不是事实",
      tone: tone("receipt", receipt.verification),
      word: receipt.verification,
      lines: [el("div", {}, text(receipt.verification_detail))],
      subs: ["Stored",
        chip(receipt.stored.available ? "available" : "missing",
          receipt.stored.available ? "info" : "neutral"),
        receipt.stored.available ? receipt.stored.size + " bytes" : "—"]
    }));

    row.appendChild(gate({
      kicker: "工作工程 Working Project",
      scope: "生成时观察 · 不属于历史回执",
      tone: tone("status", working.overall.status),
      word: working.overall.status,
      exit: working.overall.exit_code,
      lines: [
        el("div", { className: "chips" }, badge(working.status, "relation")),
        el("div", {}, text(working.note))
      ],
      subs: ["Semantic drift", boolChip(working.semantic_drift, "是 yes", "否 no"),
        "Reference", revLabel(working.reference_revision_id)]
    }));
  }

  function signal(o) {
    var node = el("article", { className: "signal", dataset: { tone: o.tone || "neutral" } });
    node.appendChild(el("div", { className: "signal-top" },
      el("span", { className: "toolbar-label" }, o.label),
      o.tag ? chip(o.tag, o.tone) : null));
    node.appendChild(el("div", {
      className: "signal-value" + (o.word ? " signal-value--word" : "")
    }, o.value));
    if (o.list && o.list.length) {
      var list = el("ul", { className: "signal-list" });
      o.list.forEach(function (item) {
        if (item === null || item === undefined) { return; }
        list.appendChild(el("li", {}, item));
      });
      node.appendChild(list);
    }
    if (o.goto) {
      node.appendChild(el("div", { className: "signal-foot" },
        el("button", { type: "button", className: "goto", dataset: o.goto }, o.gotoLabel)));
    }
    return node;
  }

  function renderSignals() {
    var overview = data.overview;
    var row = clear($("signal-row"));
    var scopeTrusted = overview.scope_trust.state === "TRUSTED";
    var pins = data.evidence.pins;

    var unauthorized = overview.unauthorized_changes;
    var unauthorizedList = unauthorized.slice(0, 3).map(function (change) {
      return el("span", {}, designatorLabel(change) + " · " + fieldLabel(change.field) + " ",
        el("span", { className: "mono" },
          valueText(change.before) + " → " + valueText(change.after)));
    });
    if (!unauthorized.length) {
      unauthorizedList = [scopeTrusted
        ? (overview.overall.evidence_complete ? "已记录 Revision 中未确认越权修改。"
          : "已记录 Revision 中未确认越权修改，证据不完整。")
        : "无法判定：批准范围不可信。"];
    }
    row.appendChild(signal({
      label: "越权修改 Unauthorized",
      value: String(unauthorized.length),
      tone: unauthorized.length ? "block"
        : (scopeTrusted && overview.overall.evidence_complete ? "pass" : "unknown"),
      list: unauthorizedList,
      goto: { goto: "changes", filterAuth: "UNAUTHORIZED" },
      gotoLabel: "筛选 UNAUTHORIZED"
    }));

    var gaps = overview.evidence_gaps;
    var counts = { BLOCKING: 0, DEGRADED: 0, INFO: 0 };
    gaps.forEach(function (gap) {
      counts[gap.severity] = (counts[gap.severity] || 0) + 1;
    });
    var gapTone = counts.BLOCKING ? "block"
      : (counts.DEGRADED ? "unknown" : (gaps.length ? "info" : "pass"));
    row.appendChild(signal({
      label: "证据缺口 Evidence gaps",
      value: String(gaps.length),
      tone: gapTone,
      list: ["BLOCKING " + counts.BLOCKING + " · DEGRADED " + counts.DEGRADED + " · INFO " + counts.INFO]
        .concat(gaps.slice(0, 3).map(function (gap) {
          return el("span", { className: "mono" }, gap.code);
        })),
      goto: { goto: "overview", target: "overview-gaps-block" },
      gotoLabel: "查看缺口明细"
    }));

    var scope = overview.scope_trust;
    row.appendChild(signal({
      label: "Scope Trust",
      value: scope.state,
      word: true,
      tone: tone("scope", scope.state),
      list: [
        scope.problem ? scope.problem : "problem: none",
        "pins: " + (pins.supplied ? (pins.origin || "origin 未标注") : "无 pins"),
        pins.origin === "fixture-simulated-owner" ? "演示夹具 · 模拟 Owner 审批" : null
      ],
      goto: { goto: "intent" },
      gotoLabel: "查看 Intent & Scope"
    }));

    var trace = overview.trace_trust;
    row.appendChild(signal({
      label: "Trace Trust",
      value: trace.state,
      word: true,
      tone: tone("trace", trace.state),
      list: [
        "verified edges " + trace.verified_edges + " / " + trace.required_edges,
        "operations " + trace.operations + " 记录 · " + trace.usable_operations + " 可用"
      ],
      goto: { goto: "timeline" },
      gotoLabel: "查看 Flight Timeline"
    }));
  }

  /* ---------- identity, questions, notices ---------- */

  function renderIdentity() {
    $("generated-at").textContent = data.generated_at;
    $("review-title").textContent = data.task.task_id + " · " + data.run.run_id;
    $("review-objective").textContent = data.intent.objective || "未记录 objective。";
    var meta = clear($("review-meta"));
    function item(label, value) {
      meta.appendChild(el("li", {}, label + " ", el("b", {}, value)));
    }
    item("Project", data.task.project_id);
    item("Executor", data.run.executor);
    item("Revisions", String(data.timeline.revisions.length));
    item("Revision edges", String(data.timeline.edges.length));
    item("Operations", String(data.run.operation_count));
    item("Run created", data.run.created_at);
    item("Schema", data.schema);
  }

  function renderQuestions() {
    var overview = data.overview;
    $("q-requested").textContent = data.intent.objective || "未记录 objective。";
    $("q-executed").textContent = data.timeline.revisions.length + " 个 Revision、" +
      data.run.operation_count + " 条已记录 Operation、" +
      data.intent_scope.final_semantic_delta.length + " 项最终语义变化。";

    var unauthorized = overview.unauthorized_changes.length;
    if (unauthorized) {
      $("q-unauthorized").textContent = "Core Engine 确认 " + unauthorized + " 项越权修改。";
    } else if (overview.working_project.status === "SEMANTIC_DRIFT") {
      $("q-unauthorized").textContent = "已记录 Revision 中未确认越权修改，但工作工程自最后一个 Revision 起已发生漂移。";
    } else if (overview.scope_trust.state === "TRUSTED") {
      $("q-unauthorized").textContent = overview.overall.evidence_complete
        ? "未确认越权修改。"
        : "未确认越权修改，但证据不完整。";
    } else {
      $("q-unauthorized").textContent = "无法判定：批准范围不可信。";
    }

    if (unauthorized) {
      var levels = [];
      var revisions = [];
      overview.unauthorized_changes.forEach(function (change) {
        var level = change.localization ? change.localization.level : "UNKNOWN";
        if (levels.indexOf(level) < 0) { levels.push(level); }
        var label = revLabel(change.localization ? change.localization.after_revision : null);
        if (revisions.indexOf(label) < 0) { revisions.push(label); }
      });
      $("q-located").textContent = "归因级别 " + levels.join(" / ") +
        "；Revision 区间 " + revisions.join("、") + "。";
    } else if (overview.evidence_gaps.length) {
      $("q-located").textContent = "未确认越权修改。仍有 " +
        overview.evidence_gaps.length + " 项证据缺口，详见 Evidence gaps。";
    } else {
      $("q-located").textContent = "已记录 Revision 中未引入问题。";
    }
  }

  function renderNotices() {
    var notices = [];
    var overview = data.overview;
    if (data.receipt.verification === "MISMATCH") {
      notices.push(["BLOCKING", "Stored receipt 不匹配",
        "Stored receipt 与由已记录 Revision 及 Owner pins 复算出的回执不一致。下方判定来自证据复算，Stored 声明不被信任。"]);
    } else if (data.receipt.verification === "INVALID") {
      notices.push(["BLOCKING", "Stored receipt 无法解析",
        "Stored receipt 不是合法 JSON。下方判定来自证据复算。"]);
    } else if (data.receipt.verification === "MISSING") {
      notices.push(["INFO", "Stored receipt 缺失",
        "本次 Run 没有 Stored receipt。报告由已记录 Revision 与 Owner pins 复算生成。"]);
    }
    if (overview.scope_trust.state !== "TRUSTED") {
      notices.push(["BLOCKING", "批准范围不可信",
        overview.scope_trust.problem || "没有可独立 pin 的批准范围。"]);
    }
    if (overview.trace_trust.state === "UNVERIFIED") {
      notices.push(["DEGRADED", "Operation trace 未通过校验",
        "操作证据无法对 supplied trace head 校验，变化归因可能停留在 INTERVAL。"]);
    } else if (overview.trace_trust.state === "NOT_SUPPLIED") {
      notices.push(["DEGRADED", "未提供 Operation trace",
        "没有外部 pin 的 trace head，变化归因可能停留在 INTERVAL。"]);
    }
    if (overview.working_project.status === "SEMANTIC_DRIFT") {
      notices.push(["BLOCKING", "工作工程发生漂移",
        "工作工程与最后一个已记录 Revision 存在语义差异。历史回执不变；工作工程判定反映生成时的较新状态。"]);
    }
    var root = clear($("global-notices"));
    if (!notices.length) {
      root.hidden = true;
      return;
    }
    root.hidden = false;
    notices.forEach(function (notice) {
      root.appendChild(el("div", { className: "notice", dataset: { severity: notice[0] } },
        badge(notice[0], "severity"),
        el("div", {},
          el("div", { className: "notice-title" }, notice[1]),
          el("p", { className: "notice-text" }, notice[2]))));
    });
  }

  function renderTabMeta() {
    var summary = data.intent_scope.summary || {};
    function set(name, value, title) {
      var node = document.querySelector('[data-tabmeta="' + name + '"]');
      if (!node) { return; }
      node.textContent = value;
      if (title) { node.setAttribute("title", title); }
    }
    set("overview", data.overview.evidence_gaps.length + " gaps");
    set("intent", summary.approved_changes + " / " + summary.required_changes,
      "approved / required changes");
    set("timeline", data.timeline.edges.length + " edges");
    set("changes", String(data.changes.length));
    set("receipt", data.receipt.verification);
  }

  /* ---------- overview ---------- */

  function scopeTrustBlock(scope) {
    var block = el("div", {});
    block.appendChild(kv("State", badge(scope.state, "scope"),
      scope.problem ? " " + scope.problem : ""));
    block.appendChild(kv("Scope supplied", boolChip(scope.scope_supplied, "是 yes", "否 no")));
    block.appendChild(kv("Pinned digest", hashChip(scope.pinned_scope_hash)));
    block.appendChild(kv("Local digest", hashChip(scope.scope_hash)));
    block.appendChild(kv("Pin matches", boolChip(scope.pin_matches, "是 yes", "否 no")));
    block.appendChild(kv("Approver", text(scope.approver)));
    block.appendChild(kv("Approver separated", boolChip(scope.approver_separated, "是 yes", "否 no")));
    block.appendChild(kv("Intent bound", boolChip(scope.intent_bound, "是 yes", "否 no")));
    block.appendChild(kv("Baseline bound", boolChip(scope.baseline_bound, "是 yes", "否 no")));
    block.appendChild(kv("Requirements", badge(scope.requirements.state, "scope"),
      scope.requirements.problem ? " " + scope.requirements.problem : ""));
    block.appendChild(kv("Requirements pin matches",
      boolChip(scope.requirements.pin_matches, "是 yes", "否 no")));
    return block;
  }

  function traceTrustBlock(trace) {
    var block = el("div", {});
    block.appendChild(kv("State", badge(trace.state, "trace"),
      trace.problem ? " " + trace.problem : ""));
    block.appendChild(kv("External head", hashChip(trace.expected_head)));
    block.appendChild(kv("Recorded hint", hashChip(trace.recorded_head_hint)));
    block.appendChild(kv("Registry", trace.registry_supplied
      ? trace.registry_entries + " 个 operation id" : "not supplied"));
    block.appendChild(kv("Operations", trace.operations + " 记录 / " + trace.usable_operations + " 可用"));
    block.appendChild(kv("Edges", trace.verified_edges + " 已校验 / " + trace.required_edges + " 必需"));
    block.appendChild(kv("Observation problems", trace.observation_problems.length
      ? bulletList(trace.observation_problems) : "none"));
    return block;
  }

  function verdictDetail(label, verdict) {
    var node = el("div", {});
    node.appendChild(kv(label, badge(verdict.status, "status"),
      " " + verdict.violations.length + " 项 violation · " + verdict.unknown.length + " 项 unknown"));
    if (verdict.violations.length) {
      node.appendChild(subhead("Violations"));
      node.appendChild(deltaTable(verdict.violations));
    }
    if (verdict.unknown.length) {
      node.appendChild(subhead("Unknown"));
      node.appendChild(bulletList(verdict.unknown));
    }
    return node;
  }

  function renderOverview() {
    var overview = data.overview;

    var verdicts = clear($("overview-verdicts"));
    verdicts.appendChild(kv("Overall（历史复算）", badge(overview.overall.status, "status"),
      " " + overview.overall.reasons.join(", ")));
    verdicts.appendChild(kv("Exit code", el("span", { className: "mono" },
      String(overview.overall.exit_code))));
    verdicts.appendChild(kv("Evidence complete",
      boolChip(overview.overall.evidence_complete, "是 yes", "否 no")));
    verdicts.appendChild(kv("Scope verified",
      boolChip(overview.overall.scope_verified, "是 yes", "否 no")));
    verdicts.appendChild(kv("Trace verified",
      boolChip(overview.overall.trace_verified, "是 yes", "否 no")));
    verdicts.appendChild(verdictDetail("Current（baseline → 最终 Revision）", overview.current));
    verdicts.appendChild(verdictDetail("Historical（全部 Revision edges）", overview.history));

    var trust = clear($("overview-trust"));
    var scopeCol = el("div", {});
    scopeCol.appendChild(subhead("批准范围 Approved scope"));
    scopeCol.appendChild(scopeTrustBlock(overview.scope_trust));
    var traceCol = el("div", {});
    traceCol.appendChild(subhead("操作轨迹 Operation trace"));
    traceCol.appendChild(traceTrustBlock(overview.trace_trust));
    trust.appendChild(el("div", { className: "edge-cols" }, scopeCol, traceCol));

    var fulfillment = clear($("overview-fulfillment"));
    fulfillment.appendChild(kv("Status", badge(overview.task_fulfillment.status, "fulfill")));
    if (overview.task_fulfillment.required.length) {
      fulfillment.appendChild(table(["要求变更 Required change", "状态 Status", "观察值 Observed"],
        overview.task_fulfillment.required.map(function (outcome) {
          return el("tr", {},
            el("td", { className: "cell-strong" }, deltaLabel(outcome.change)),
            el("td", {}, badge(outcome.status, "fulfill")),
            el("td", { className: "mono" }, valueText(outcome.observed)));
        })));
    } else {
      fulfillment.appendChild(empty("本任务未声明要求变更。"));
    }
    if (overview.task_fulfillment.unknown.length) {
      fulfillment.appendChild(kv("Unknown", bulletList(overview.task_fulfillment.unknown)));
    }

    var working = overview.working_project;
    var workingNode = clear($("overview-working"));
    workingNode.appendChild(kv("Relationship", badge(working.status, "relation"), " " + working.note));
    workingNode.appendChild(kv("历史回执 Historical receipt", badge(overview.overall.status, "status"),
      " 以冻结 Revision 为准"));
    workingNode.appendChild(kv("工作工程判定 Working verdict", badge(working.overall.status, "status"),
      " " + working.overall.reasons.join(", ")));
    workingNode.appendChild(kv("Semantic drift", boolChip(working.semantic_drift, "是 yes", "否 no")));
    workingNode.appendChild(kv("Reference revision", revLabel(working.reference_revision_id)));
    workingNode.appendChild(kv("Reference snapshot", hashChip(working.reference_snapshot)));
    workingNode.appendChild(kv("Working snapshot", hashChip(working.working_snapshot)));
    workingNode.appendChild(kv("Working semantic hash", hashChip(working.working_semantic_hash)));
    if (working.verdict.violations.length) {
      workingNode.appendChild(subhead("工作工程越权修改 Working project violations"));
      workingNode.appendChild(deltaTable(working.verdict.violations));
    }
    if (working.unknown.length) {
      workingNode.appendChild(kv("Unknown", bulletList(working.unknown)));
    }

    var unauthorizedNode = clear($("overview-unauthorized"));
    $("overview-unauthorized-meta").textContent =
      overview.unauthorized_changes.length + " 项";
    if (overview.unauthorized_changes.length) {
      unauthorizedNode.appendChild(changeTable(overview.unauthorized_changes));
    } else if (overview.scope_trust.state === "TRUSTED") {
      unauthorizedNode.appendChild(empty(overview.overall.evidence_complete
        ? "已记录 Revision 中未确认越权修改。"
        : "已记录 Revision 中未确认越权修改，证据不完整。",
        overview.overall.evidence_complete ? "pass" : "neutral"));
    } else {
      unauthorizedNode.appendChild(empty("批准范围不可信，无法确认是否存在越权修改。", "block"));
    }

    var gapsNode = clear($("overview-gaps"));
    $("overview-gaps-meta").textContent = overview.evidence_gaps.length + " 项";
    gapsNode.appendChild(gapList(overview.evidence_gaps));

    var run = clear($("overview-run"));
    run.appendChild(kv("Task", el("span", { className: "mono" }, data.task.task_id)));
    run.appendChild(kv("Run", el("span", { className: "mono" }, data.run.run_id)));
    run.appendChild(kv("Project", el("span", { className: "mono" }, data.task.project_id)));
    run.appendChild(kv("Executor", text(data.run.executor)));
    run.appendChild(kv("Run created", text(data.run.created_at)));
    run.appendChild(kv("Revisions", String(data.run.revision_count)));
    run.appendChild(kv("Operations", String(data.run.operation_count)));
    run.appendChild(kv("Generated", text(data.generated_at)));
    run.appendChild(kv("Baseline matches",
      boolChip(data.task.baseline_matches, "是 yes", "否 no")));
    run.appendChild(kv("Baseline snapshot", hashChip(data.task.baseline_snapshot_hash)));
    run.appendChild(kv("Task path", code(data.source.task_path)));
    run.appendChild(kv("Run path", code(data.source.run_path)));
    run.appendChild(kv("Pins path", data.source.pins_path ? code(data.source.pins_path) : "none supplied"));
    run.appendChild(kv("Registry path",
      data.source.registry_path ? code(data.source.registry_path) : "none supplied"));
    run.appendChild(kv("Receipt path",
      data.source.receipt_path ? code(data.source.receipt_path) : "none"));
    run.appendChild(kv("Pins origin",
      data.source.pin_origin ? code(data.source.pin_origin) : "none"));
    run.appendChild(kv("Receipt origin", code(data.source.receipt_origin)));
  }

  /* ---------- intent & scope ---------- */

  function renderIntent() {
    var intent = data.intent_scope;

    var objective = clear($("intent-objective"));
    objective.appendChild(kv("Task", el("span", { className: "mono" }, data.task.task_id)));
    objective.appendChild(kv("Project", el("span", { className: "mono" }, data.task.project_id)));
    objective.appendChild(kv("Objective", text(data.intent.objective)));
    objective.appendChild(kv("Executor", text(data.task.executor)));
    objective.appendChild(kv("Acceptance fields", data.intent.acceptance_fields.join(", ")));
    objective.appendChild(kv("Intent hash", hashChip(data.intent.intent_hash)));

    var scope = clear($("intent-scope-trust"));
    scope.appendChild(kv("Approved scope", badge(intent.approved_scope.state, "scope"),
      intent.approved_scope.problem ? " " + intent.approved_scope.problem : ""));
    scope.appendChild(kv("Approved scope available",
      boolChip(intent.approved_scope.available, "是 yes", "否 no")));
    scope.appendChild(kv("Pin matches",
      boolChip(intent.approved_scope.pin_matches, "是 yes", "否 no")));
    scope.appendChild(kv("Approver", text(intent.approved_scope.approver)));
    scope.appendChild(kv("Required changes", badge(intent.required_changes.state, "scope"),
      intent.required_changes.problem ? " " + intent.required_changes.problem : ""));
    scope.appendChild(kv("Requirements declared",
      boolChip(intent.required_changes.declared, "是 yes", "否 no")));
    scope.appendChild(kv("Requirements pin matches",
      boolChip(intent.required_changes.pin_matches, "是 yes", "否 no")));
    scope.appendChild(kv("Requirements approver", text(intent.required_changes.approver)));

    $("intent-approved-meta").textContent = intent.approved_scope.changes.length + " 项";
    clear($("intent-approved")).appendChild(changeTable(intent.approved_scope.changes, {
      emptyMessage: intent.approved_scope.available
        ? "批准范围不包含任何变更。" : "没有可用的批准范围。",
      emptyTone: intent.approved_scope.available ? null : "block"
    }));

    $("intent-required-meta").textContent = intent.required_changes.changes.length + " 项";
    clear($("intent-required")).appendChild(changeTable(intent.required_changes.changes, {
      fulfillment: true,
      emptyMessage: intent.required_changes.declared
        ? "未声明任何要求变更。" : "本任务未声明要求变更。"
    }));

    $("intent-final-meta").textContent = intent.final_semantic_delta.length + " 项";
    clear($("intent-final")).appendChild(changeTable(intent.final_semantic_delta, {
      emptyMessage: "Baseline 与最终 Revision 之间没有语义增量。"
    }));

    var unfulfilled = clear($("intent-unfulfilled"));
    if (intent.unfulfilled_requirements.length) {
      unfulfilled.appendChild(table(["要求 Requirement", "状态 Status", "观察值 Observed"],
        intent.unfulfilled_requirements.map(function (item) {
          return el("tr", {},
            el("td", { className: "cell-strong" }, deltaLabel(item.change)),
            el("td", {}, badge(item.status, "fulfill")),
            el("td", { className: "mono" }, valueText(item.observed)));
        })));
    } else {
      unfulfilled.appendChild(empty("所有已声明的要求均已满足。", "pass"));
    }

    var unauthorized = clear($("intent-unauthorized"));
    if (intent.unauthorized_changes.length) {
      unauthorized.appendChild(changeTable(intent.unauthorized_changes));
    } else {
      unauthorized.appendChild(empty("已记录 Revision 中未确认越权修改。", "pass"));
    }
  }

  /* ---------- flight timeline ---------- */

  function tapeNode(revision) {
    var files = Object.keys(revision.files || {});
    var node = el("div", { className: "tape-node" },
      el("div", { className: "tape-node-head" },
        el("span", { className: "tape-label" }, revision.label),
        boolChip(revision.comparable, "可比", "不可比")),
      hashLine("revision", revision.revision_id),
      hashLine("snapshot", revision.snapshot_hash),
      hashLine("semantic", revision.semantic_hash));
    if (files.length) {
      var details = el("details", { className: "tape-files" },
        el("summary", {}, files.length + " 个原生文件 native files"));
      files.forEach(function (name) {
        details.appendChild(kv(name, hashChip(revision.files[name])));
      });
      node.appendChild(details);
    }
    if (revision.unknown && revision.unknown.length) {
      node.appendChild(el("div", { className: "cell-sub" }, "unknown: " + revision.unknown.join("; ")));
    }
    return node;
  }

  function tapeEdge(edge) {
    var segs = edge.changes.map(function (change) {
      return el("span", {
        className: "tape-seg",
        dataset: { auth: change.authorization || "UNKNOWN" },
        title: designatorLabel(change) + " · " + fieldLabel(change.field) + ": " +
          valueText(change.before) + " → " + valueText(change.after)
      });
    });
    if (!segs.length) { segs.push(el("span", { className: "tape-seg tape-seg--none" })); }
    if (edge.gaps.length) {
      segs.push(el("span", {
        className: "tape-seg tape-seg--gap",
        title: edge.gaps.map(function (gap) { return gap.severity + " " + gap.code; }).join(" | ")
      }));
    }
    var levels = new Set(edge.changes.filter(function (change) { return change.localization; })
      .map(function (change) { return change.localization.level; }));
    (GAP_ATTRIBUTIONS.get(edge.to.revision_id) || []).forEach(function (entry) {
      levels.add(entry.level);
    });
    var meta = el("div", { className: "tape-meta" },
      el("span", {}, edge.changes.length + " 变化"),
      el("span", {}, edge.operations.length + " 操作"),
      edge.gaps.length ? el("span", {}, edge.gaps.length + " 缺口") : null);
    levels.forEach(function (level) { meta.appendChild(badge(level, "level")); });
    return el("div", { className: "tape-edge" },
      el("div", { className: "tape-bar" }, segs, el("span", { className: "tape-arrow" }, "▸")),
      meta);
  }

  function tapeLegend() {
    return el("div", { className: "tape-legend" },
      el("span", {}, el("i", { dataset: { auth: "APPROVED" } }), "APPROVED"),
      el("span", {}, el("i", { dataset: { auth: "UNAUTHORIZED" } }), "UNAUTHORIZED"),
      el("span", {}, el("i", { dataset: { auth: "UNKNOWN" } }), "UNKNOWN 授权"),
      el("span", {}, el("i", { className: "gap" }), "证据缺口 Evidence gap"),
      el("span", { className: "faint" },
        "每段代表该 Revision 区间内引入的一项变化；颜色直接取自 changes[].authorization。"));
  }

  function renderTimelineRevisions() {
    var container = clear($("timeline-revisions"));
    var rail = el("div", { className: "tape-rail" });
    data.timeline.revisions.forEach(function (revision) {
      rail.appendChild(tapeNode(revision));
      var edge = EDGE_BY_FROM[revision.revision_id];
      if (edge) { rail.appendChild(tapeEdge(edge)); }
    });
    container.appendChild(el("div", { className: "tape" }, rail, tapeLegend()));
  }

  function edgeCard(edge, changes, filtered) {
    var details = el("details", { className: "edge", id: "edge-" + edge.index, open: true });
    if (filtered && !changes.length) { details.setAttribute("data-empty", "true"); }
    var verified = edge.operations.some(function (operation) { return operation.verified; });

    details.appendChild(el("summary", { className: "edge-head" },
      el("div", { className: "edge-head-main" },
        el("span", { className: "edge-title" }, edge.from.label + " → " + edge.to.label),
        el("span", { className: "edge-counts" }, "edge " + edge.index + " · " +
          edge.changes.length + " 变化 · " + edge.operations.length + " 操作" +
          (filtered ? " · 筛选后 " + changes.length : ""))),
      el("div", { className: "edge-badges" },
        chip("trace " + (verified ? "verified" : "not verified"), verified ? "pass" : "unknown"),
        edge.gaps.length
          ? chip(edge.gaps.length + " edge gap", "unknown")
          : chip("no edge gap", "pass"))));

    var left = el("div", {});
    left.appendChild(subhead("变化 Changes"));
    left.appendChild(changes.length
      ? changeTable(changes)
      : empty(filtered ? "该区间没有匹配筛选的变化。" : "该 Revision 区间没有观察到语义变化。"));

    var right = el("div", {});
    right.appendChild(subhead("操作证据 Operation evidence"));
    if (edge.operations.length) {
      edge.operations.forEach(function (operation) { right.appendChild(operationCard(operation)); });
    } else {
      right.appendChild(empty("没有 Operation 记录锚定到该 Revision 区间。"));
    }

    var body = el("div", { className: "edge-body" },
      el("div", { className: "edge-cols" }, left, right));
    if (edge.gaps.length) {
      var gapBox = el("div", {});
      gapBox.appendChild(subhead("区间证据缺口 Edge evidence gaps"));
      gapBox.appendChild(gapList(edge.gaps));
      body.appendChild(gapBox);
    }
    (GAP_ATTRIBUTIONS.get(edge.to.revision_id) || []).forEach(function (entry) {
      body.appendChild(kv("证据缺口归因 Evidence gap attribution", badge(entry.level, "level"),
        " " + revLabel(entry.before_revision) + " → " + revLabel(entry.after_revision)));
    });
    details.appendChild(body);
    return details;
  }

  var timelineState = { level: "ALL", query: "" };

  function renderTimeline() {
    renderTimelineRevisions();
    var root = clear($("timeline-edges"));
    var query = timelineState.query.trim().toLowerCase();
    var filtered = timelineState.level !== "ALL" || query !== "";
    var total = 0;
    var shown = 0;
    data.timeline.edges.forEach(function (edge) {
      var changes = edge.changes.filter(function (change) {
        if (timelineState.level !== "ALL" &&
          (!change.localization || change.localization.level !== timelineState.level)) {
          return false;
        }
        if (!query) { return true; }
        return searchableChange(change).indexOf(query) >= 0 ||
          edge.operations.some(function (operation) {
            return searchableOperation(operation).indexOf(query) >= 0;
          });
      });
      total += edge.changes.length;
      shown += changes.length;
      root.appendChild(edgeCard(edge, changes, filtered));
    });
    $("timeline-count").textContent = filtered
      ? shown + " / " + total + " 变化"
      : total + " 变化";
  }

  /* ---------- semantic change inspector ---------- */

  var changeState = { authorization: "ALL", field: "ALL", query: "" };

  function renderChangeInspector() {
    var filtered = data.changes.filter(function (change) {
      if (changeState.authorization !== "ALL" && change.authorization !== changeState.authorization) {
        return false;
      }
      if (changeState.field !== "ALL" && change.field !== changeState.field) { return false; }
      if (!changeState.query) { return true; }
      return searchableChange(change).indexOf(changeState.query.toLowerCase()) >= 0;
    });
    $("change-count").textContent = filtered.length + " / " + data.changes.length + " 变化";
    clear($("change-list")).appendChild(changeTable(filtered, {
      emptyMessage: "没有匹配筛选的语义变化。"
    }));
  }

  /* ---------- design receipt ---------- */

  function anchorRow(name, computed, pinned, state) {
    var stateChip;
    if (pinned === null || pinned === undefined) {
      stateChip = chip("未提供 pinned", "neutral");
    } else if (state === null || state === undefined) {
      stateChip = chip("不可用", "neutral");
    } else {
      stateChip = chip(state ? "pin match" : "pin mismatch", state ? "pass" : "block");
    }
    return el("div", { className: "anchor" },
      el("span", { className: "anchor-name" }, name),
      el("span", {}, el("span", { className: "cell-sub" }, "computed "), hashChip(computed)),
      el("span", {}, el("span", { className: "cell-sub" }, "pinned "), hashChip(pinned)),
      el("span", { className: "anchor-state" }, stateChip));
  }

  function legendRow(label, kind, description) {
    return el("div", { className: "legend-row" },
      el("span", {}, badge(label, kind)),
      el("span", {}, description));
  }

  function renderReceipt() {
    var receipt = data.receipt;
    var evidence = data.evidence;

    $("receipt-verification-meta").textContent = receipt.stored.available
      ? "stored receipt available" : "stored receipt missing";

    var verify = clear($("receipt-verification"));
    var main = el("div", {},
      el("div", { className: "toolbar-label" }, "Stored 声明与本次复算的关系"),
      el("div", { className: "verify-word" }, receipt.verification),
      el("p", { className: "verify-detail" }, text(receipt.verification_detail)));
    if (receipt.verification_note) {
      main.appendChild(el("p", { className: "verify-note" }, "Selection note: " + receipt.verification_note));
    }
    if (receipt.note) {
      main.appendChild(el("p", { className: "verify-note" }, receipt.note));
    }
    var side = el("div", {});
    side.appendChild(kv("Stored receipt", receipt.stored.available
      ? el("span", {}, code(receipt.stored.path), " · " + receipt.stored.size + " bytes")
      : faint("不可用 not available")));
    side.appendChild(kv("Parse error", receipt.stored.parse_error
      ? code(receipt.stored.parse_error) : "none"));
    side.appendChild(kv("Core Recomputed Verdict",
      badge(receipt.recomputed.document.overall.status, "status")));
    side.appendChild(kv("Recomputed size", receipt.recomputed.size + " bytes"));
    verify.appendChild(el("div", {
      className: "verify", dataset: { tone: tone("receipt", receipt.verification) }
    }, main, side));

    var equal = receipt.stored.sha256
      ? receipt.stored.sha256 === receipt.recomputed.sha256 : null;
    var hashes = clear($("receipt-hashes"));
    hashes.appendChild(el("div", { className: "compare" },
      el("div", { className: "compare-card" },
        el("span", { className: "toolbar-label" }, "Stored · 外部声明"),
        receipt.stored.sha256 ? hashChip(receipt.stored.sha256) : faint("不可用"),
        el("span", { className: "cell-sub" },
          receipt.stored.available ? receipt.stored.size + " bytes" : "—")),
      el("div", { className: "compare-mid" }, equal === null ? "?" : (equal ? "=" : "≠")),
      el("div", { className: "compare-card" },
        el("span", { className: "toolbar-label" }, "Recomputed · 本次复算"),
        hashChip(receipt.recomputed.sha256),
        el("span", { className: "cell-sub" }, receipt.recomputed.size + " bytes"))));
    hashes.appendChild(kv("字节一致 Byte-equal", equal === null
      ? faint("无法判定：没有 Stored SHA-256")
      : boolChip(equal, "是 yes", "否 no")));

    var anchors = clear($("receipt-anchors"));
    anchors.appendChild(el("div", { className: "anchor anchor--head" },
      el("span", { className: "anchor-name" }, "锚点 Anchor"),
      el("span", {}, "computed"),
      el("span", {}, "pinned"),
      el("span", { className: "anchor-state" }, "state")));
    anchors.appendChild(anchorRow("Scope hash", receipt.anchors.scope_hash,
      receipt.anchors.pinned_scope_hash, data.overview.scope_trust.pin_matches));
    anchors.appendChild(anchorRow("Requirements hash", receipt.anchors.requirements_hash,
      receipt.anchors.pinned_requirements_hash,
      data.intent_scope.required_changes.pin_matches));
    anchors.appendChild(anchorRow("Trace head", receipt.anchors.trace_head,
      receipt.anchors.pinned_trace_head, receipt.anchors.trace_verified));
    anchors.appendChild(kv("Trace anchor", hashChip(receipt.anchors.trace_anchor)));

    var recheck = clear($("receipt-recheck"));
    if (receipt.independent_recheck) {
      recheck.appendChild(el("div", { className: "term-head" },
        el("span", { className: "small muted" },
          "在同一 revision 的 checkout 中执行以下命令，可从证据重新计算 Stored receipt。"),
        el("button", {
          type: "button", className: "link-button",
          dataset: { copy: receipt.independent_recheck.display }
        }, "复制命令 copy")));
      recheck.appendChild(el("pre", { className: "term" }, receipt.independent_recheck.display));
    } else {
      recheck.appendChild(empty("没有可用于独立复验的 Stored receipt。"));
    }

    $("receipt-sources-meta").textContent = evidence.sources.length + " 个来源 · read_only=" +
      String(evidence.read_only);
    var sources = clear($("receipt-sources"));
    sources.appendChild(table(["来源 Source", "类型 Kind", "信任 Trust", "存在 Present",
      "SHA-256", "备注 Note"],
      evidence.sources.map(function (source) {
        return el("tr", {},
          el("td", {}, code(source.id)),
          el("td", {}, source.kind),
          el("td", {}, badge(source.trust, "trust")),
          el("td", {}, boolChip(source.present, "是", "否")),
          el("td", {}, hashChip(source.sha256)),
          el("td", { className: "cell-sub" }, source.note || "—"));
      })));

    var pins = evidence.pins;
    var pinsNode = clear($("receipt-pins"));
    pinsNode.appendChild(el("div", { className: "chips" },
      pins.supplied ? chip("已提供 pins", "pass") : chip("无 pins", "unknown"),
      pins.supplied && pins.origin ? chip(pins.origin, "info") : null));
    pinsNode.appendChild(kv("Supplied", boolChip(pins.supplied, "是 yes", "否 no")));
    pinsNode.appendChild(kv("Origin", pins.origin ? code(pins.origin) : faint("未标注")));
    pinsNode.appendChild(kv("Schema", code(pins.schema)));
    pinsNode.appendChild(kv("Pins path", pins.path ? code(pins.path) : "—"));
    pinsNode.appendChild(kv("Registry path", pins.registry_path ? code(pins.registry_path) : "—"));
    pinsNode.appendChild(kv("Pins SHA-256", hashChip(pins.sha256)));
    pinsNode.appendChild(kv("Invalid entries", pins.invalid && pins.invalid.length
      ? bulletList(pins.invalid) : "none"));
    pinsNode.appendChild(kv("report_inputs.pins_source", code(evidence.report_inputs.pins_source)));

    var inputs = clear($("receipt-inputs"));
    inputs.appendChild(kv("Adapter", code(evidence.coverage.adapter)));
    inputs.appendChild(kv("Boundary", text(evidence.coverage.boundary)));
    inputs.appendChild(kv("Declared fields", evidence.coverage.fields.join(", ")));
    inputs.appendChild(kv("Read only", boolChip(evidence.read_only, "是 yes", "否 no")));
    inputs.appendChild(kv("run_explicit",
      boolChip(evidence.report_inputs.run_explicit, "是 yes", "否 no")));
    inputs.appendChild(kv("receipt_origin", code(evidence.report_inputs.receipt_origin)));
    inputs.appendChild(kv("pins_source", code(evidence.report_inputs.pins_source)));
    inputs.appendChild(kv("working_project_included",
      boolChip(evidence.report_inputs.working_project_included, "是 yes", "否 no")));

    clear($("receipt-limitations")).appendChild(bulletList(data.limitations));

    $("receipt-raw").textContent = JSON.stringify(data, null, 2);
    $("receipt-stored-raw").textContent = receipt.stored.document
      ? JSON.stringify(receipt.stored.document, null, 2) : "not available";
    $("receipt-recomputed-raw").textContent = JSON.stringify(receipt.recomputed.document, null, 2);

    var legend = clear($("receipt-legend"));
    legend.appendChild(subhead("证据来源信任级别 Evidence trust"));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("OWNER_PIN", "trust", "外部 Owner pins / registry；唯一授权锚点。"),
      legendRow("LOCAL_WORKSPACE", "trust", "Task / Run 内证据；可用于复算，但授权仍以外部 pins 为准。"),
      legendRow("UNTRUSTED_HINT", "trust", "approval/pins.json、trace.head 等工作区提示，不作为信任锚点。"),
      legendRow("CALLER_SUPPLIED", "trust", "调用方显式提供的内容，例如 receipt。")));
    legend.appendChild(subhead("判定 Verdict"));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("PASS", "status", "未发现违规且证据完整。"),
      legendRow("BLOCK", "status", "存在明确的违规或不一致。"),
      legendRow("UNKNOWN", "status", "证据不足，无法得出结论；不会显示为 PASS。")));
    legend.appendChild(subhead("授权 Authorization"));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("APPROVED", "auth", "由 Core Engine 依据批准范围判定为已授权。"),
      legendRow("UNAUTHORIZED", "auth", "由 Core Engine 判定为越权修改。"),
      legendRow("UNKNOWN", "auth", "授权来源不可信，界面不做推断。")));
    legend.appendChild(subhead("归因 Localization"));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("OPERATION", "level", "变化可归因到已校验的 Operation。"),
      legendRow("INTERVAL", "level", "变化只能归因到 Revision 区间。"),
      legendRow("UNKNOWN", "level", "无法归因到区间或操作。")));
    legend.appendChild(subhead("缺口严重度 Gap severity"));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("BLOCKING", "severity", "无法建立信任，或存在明确不一致。"),
      legendRow("DEGRADED", "severity", "证据不足，结果降级为 UNKNOWN。"),
      legendRow("INFO", "severity", "状态提示。")));
    legend.appendChild(subhead("回执校验 Receipt verification"));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("MATCH", "receipt", "Stored 与 Recomputed 字节完全一致。"),
      legendRow("MISMATCH", "receipt", "Stored 与当前证据 / pins 不一致。"),
      legendRow("MISSING", "receipt", "没有 Stored receipt。"),
      legendRow("INVALID", "receipt", "Stored 不是合法 JSON。"),
      legendRow("NOT_CHECKED", "receipt", "没有可用于复算的 pinned scope。")));
  }

  function renderFooter() {
    $("footer-schema").textContent = data.schema + " · " + data.generator.name + " " +
      data.generator.version + " · generated " + data.generated_at;
  }

  /* ---------- interactions ---------- */

  function activateTab(name) {
    document.querySelectorAll("[data-tab]").forEach(function (button) {
      var active = button.dataset.tab === name;
      button.setAttribute("aria-selected", active ? "true" : "false");
      button.tabIndex = active ? 0 : -1;
      if (active) {
        var tabBar = button.parentElement;
        var bounds = tabBar.getBoundingClientRect();
        var tabBounds = button.getBoundingClientRect();
        if (tabBounds.left < bounds.left) { tabBar.scrollLeft += tabBounds.left - bounds.left; }
        if (tabBounds.right > bounds.right) { tabBar.scrollLeft += tabBounds.right - bounds.right; }
      }
    });
    document.querySelectorAll("[data-panel]").forEach(function (panel) {
      panel.hidden = panel.dataset.panel !== name;
    });
  }

  function setupTabs() {
    var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-tab]"));
    buttons.forEach(function (button, index) {
      button.addEventListener("click", function () { activateTab(button.dataset.tab); });
      button.addEventListener("keydown", function (event) {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") { return; }
        event.preventDefault();
        var direction = event.key === "ArrowRight" ? 1 : -1;
        var next = (index + direction + buttons.length) % buttons.length;
        buttons[next].focus();
        activateTab(buttons[next].dataset.tab);
      });
    });
    activateTab("overview");
  }

  var changeAuthSync = null;
  var timelineLevelSync = null;

  function bindSegmented(containerId, key, onChange) {
    var container = $(containerId);
    var buttons = Array.prototype.slice.call(container.querySelectorAll("button"));
    function sync(value) {
      buttons.forEach(function (button) {
        button.setAttribute("aria-pressed", button.dataset[key] === value ? "true" : "false");
      });
    }
    buttons.forEach(function (button) {
      button.addEventListener("click", function () {
        sync(button.dataset[key]);
        onChange(button.dataset[key]);
      });
    });
    return sync;
  }

  function setupFilters() {
    timelineLevelSync = bindSegmented("timeline-level", "level", function (value) {
      timelineState.level = value;
      renderTimeline();
    });
    $("timeline-search").addEventListener("input", function (event) {
      timelineState.query = event.target.value;
      renderTimeline();
    });
    $("timeline-reset").addEventListener("click", resetTimeline);

    changeAuthSync = bindSegmented("change-authorization", "auth", function (value) {
      changeState.authorization = value;
      renderChangeInspector();
    });
    $("change-field").addEventListener("change", function (event) {
      changeState.field = event.target.value;
      renderChangeInspector();
    });
    $("change-search").addEventListener("input", function (event) {
      changeState.query = event.target.value;
      renderChangeInspector();
    });
    $("change-reset").addEventListener("click", function () { filterChanges("ALL"); });

    var fields = [];
    data.changes.forEach(function (change) {
      if (change.field && fields.indexOf(change.field) < 0) { fields.push(change.field); }
    });
    data.intent_scope.final_semantic_delta.forEach(function (change) {
      if (change.field && fields.indexOf(change.field) < 0) { fields.push(change.field); }
    });
    fields.sort();
    fields.forEach(function (field) {
      $("change-field").appendChild(el("option", { value: field }, fieldLabel(field)));
    });
  }

  function resetTimeline() {
    timelineState.level = "ALL";
    timelineState.query = "";
    $("timeline-search").value = "";
    timelineLevelSync("ALL");
    renderTimeline();
  }

  function filterChanges(authorization) {
    changeState.authorization = authorization;
    changeState.field = "ALL";
    changeState.query = "";
    $("change-field").value = "ALL";
    $("change-search").value = "";
    changeAuthSync(authorization);
    renderChangeInspector();
  }

  function focusTarget(target) {
    target.setAttribute("tabindex", "-1");
    target.focus({ preventScroll: true });
    target.scrollIntoView({
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block: "start"
    });
  }

  function gotoTab(name, options) {
    activateTab(name);
    if (options.filterAuth) { filterChanges(options.filterAuth); }
    focusTarget($(options.target || "panel-" + name));
  }

  function gotoEdge(index) {
    activateTab("timeline");
    if (timelineState.level !== "ALL" || timelineState.query) { resetTimeline(); }
    var node = $("edge-" + index);
    if (!node) { return; }
    node.open = true;
    focusTarget(node);
  }

  function setupGlobalActions() {
    document.addEventListener("click", function (event) {
      var reveal = event.target.closest("button[data-reveal]");
      if (reveal) {
        var value = reveal.dataset.reveal;
        var label = reveal.parentElement.querySelector(".hash-value");
        if (!label) { return; }
        var showing = label.dataset.full === "true";
        label.textContent = showing ? shortHash(value) : value;
        label.dataset.full = showing ? "false" : "true";
        reveal.textContent = showing ? "show" : "hide";
        reveal.setAttribute("aria-expanded", showing ? "false" : "true");
        reveal.title = showing ? "显示完整值 Show full value" : "收起完整值 Hide full value";
        return;
      }
      var copy = event.target.closest("button[data-copy]");
      if (copy) {
        copyValue(copy.dataset.copy, copy);
        return;
      }
      var edgeJump = event.target.closest("button[data-edge]");
      if (edgeJump) {
        gotoEdge(edgeJump.dataset.edge);
        return;
      }
      var go = event.target.closest("button[data-goto]");
      if (go) {
        gotoTab(go.dataset.goto, go.dataset);
      }
    });
  }

  function copyValue(value, button) {
    var original = button.textContent;
    function done(label) {
      button.textContent = label;
      window.setTimeout(function () { button.textContent = original; }, 1200);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(value).then(function () { done("copied"); },
        function () { fallbackCopy(value, done); });
    } else {
      fallbackCopy(value, done);
    }
  }

  function fallbackCopy(value, done) {
    var previousFocus = document.activeElement;
    var area = document.createElement("textarea");
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try {
      done(document.execCommand("copy") ? "copied" : "copy failed");
    } catch (ignored) {
      done("copy failed");
    }
    document.body.removeChild(area);
    previousFocus.focus({ preventScroll: true });
  }

  function setupTheme() {
    var button = $("theme-toggle");
    if (!button) { return; }
    function isDark() {
      var pinned = document.documentElement.getAttribute("data-theme");
      if (pinned) { return pinned === "dark"; }
      return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    }
    function refresh() {
      var dark = isDark();
      button.setAttribute("aria-pressed", dark ? "true" : "false");
      button.textContent = dark ? "浅色 Light" : "深色 Dark";
    }
    button.addEventListener("click", function () {
      document.documentElement.setAttribute("data-theme", isDark() ? "light" : "dark");
      refresh();
    });
    refresh();
  }

  renderIdentity();
  renderGateBoard();
  renderSignals();
  renderQuestions();
  renderNotices();
  renderTabMeta();
  renderOverview();
  renderIntent();
  renderTimeline();
  renderChangeInspector();
  renderReceipt();
  renderFooter();
  setupTabs();
  setupFilters();
  setupGlobalActions();
  setupTheme();
})();
