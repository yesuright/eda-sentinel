(function () {
  "use strict";

  var data = JSON.parse(document.getElementById("review-data").textContent);
  var language;
  var defaultTitle = document.title === "EDA Sentinel Review · " +
    (data.task.task_id || "review") + " / " + (data.run.run_id || "run");
  var patterns = REVIEW_LOCALE.diagnostic_patterns.map(function (entry) {
    return [new RegExp(entry[0], "u"), entry[1]];
  });

  function initialLanguage() {
    var explicit = new URLSearchParams(location.search).get("lang");
    if (explicit === "en" || explicit === "zh-CN") { return explicit; }
    var preferred = (navigator.languages || [navigator.language]).find(function (tag) {
      return /^(zh|en)(-|$)/i.test(tag);
    });
    return /^zh(-|$)/i.test(preferred || "") ? "zh-CN" : "en";
  }

  function format(message, values) {
    return message.replace(/\{(\d+)\}/g, function (_, index) { return String(values[index]); });
  }

  function t(key) {
    if (!Object.hasOwn(REVIEW_LOCALE.ui, key)) { throw new Error("Missing review translation: " + key); }
    return format(language === "zh-CN" ? REVIEW_LOCALE.ui[key] : key,
      Array.prototype.slice.call(arguments, 1));
  }

  function diagnostic(message) {
    if (!message || language === "en") { return text(message); }
    if (Object.hasOwn(REVIEW_LOCALE.diagnostics, message)) { return REVIEW_LOCALE.diagnostics[message]; }
    for (var entry of patterns) {
      var match = entry[0].exec(message);
      if (match) { return format(entry[1], match.slice(1)); }
    }
    var native = /^(.+): (.+)$/u.exec(message);
    if (native && Object.hasOwn(REVIEW_LOCALE.diagnostics, native[2])) {
      return native[1] + "：" + REVIEW_LOCALE.diagnostics[native[2]];
    }
    return t("Original diagnostic: {0}", message);
  }

  function codeLabel(value) {
    var snapshot = /^snapshot ([a-f0-9]+)$/.exec(value);
    if (snapshot) { return t("Snapshot {0}", snapshot[1]); }
    return Object.hasOwn(REVIEW_LOCALE.codes, value)
      ? REVIEW_LOCALE.codes[value][language === "zh-CN" ? 1 : 0] : text(value);
  }

  function describeCode(value) {
    return { title: value + " · " + codeLabel(value), dataset: { code: value } };
  }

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
    return el("span", Object.assign({ className: "badge badge--" + tone(kind, value) },
      describeCode(value)), kind === "status" ? value : codeLabel(value));
  }

  function boolChip(value, yesLabel, noLabel) {
    if (value === null || value === undefined) { return chip(t("Unavailable"), "neutral"); }
    return chip(value ? (yesLabel || t("Yes")) : (noLabel || t("No")), value ? "pass" : "neutral");
  }

  function shortHash(value) {
    return value ? String(value).slice(0, 12) + "…" : t("Unavailable");
  }

  function hashChip(value) {
    if (!value) { return faint("Unavailable"); }
    var label = el("code", { className: "mono hash-value" }, shortHash(value));
    var copy = el("button", {
      type: "button", dataset: { copy: value }, text: t("Copy"), title: t("Copy full value")
    });
    var reveal = el("button", {
      type: "button", dataset: { reveal: value }, text: t("Show"), title: t("Show full value"),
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
    return Object.hasOwn(FIELD_LABELS, field) ? t(FIELD_LABELS[field]) : text(field);
  }

  function designatorLabel(change) {
    var designator = change.designator || change.object || "—";
    return change.pad ? t("{0} · pad {1}", designator, change.pad) : designator;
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
    var state = !ref.present ? chip(t("Missing"), "unknown")
      : (ref.matches ? chip(t("Hash matches"), "pass") : chip(t("Hash mismatch"), "block"));
    return el("div", { className: "hashline" }, code(ref.path), state,
      ref.sha256 ? hashChip(ref.sha256) : null);
  }

  function evidencePanel(change) {
    var loc = change.localization;
    var identity = el("div", { className: "evidence-col" },
      subhead(t("Identity")),
      kv(t("Change key"), code(change.key)),
      kv(t("Change ID"), hashChip(change.id)),
      kv(t("Policy sources"), change.policy_sources && change.policy_sources.length
        ? change.policy_sources.map(codeLabel).join(", ") : t("None")));

    var attribution = el("div", { className: "evidence-col" },
      subhead(t("Attribution")),
      kv(t("Level"), loc ? badge(loc.level, "level") : faint("None")),
      kv(t("Revision interval"), loc
        ? revLabel(loc.before_revision) + " → " + revLabel(loc.after_revision) : "—"),
      kv(t("Attributed operations"), loc && loc.attributed_ops.length
        ? loc.attributed_ops.map(function (id) { return el("div", {}, hashChip(id)); })
        : t("None")));

    var evidence = el("div", { className: "evidence-col" },
      subhead(t("Evidence")),
      kv(t("Snapshot hashes"), change.evidence.snapshot_hashes.length
        ? change.evidence.snapshot_hashes.map(function (value) { return el("div", {}, hashChip(value)); })
        : t("None")),
      kv(t("Operation IDs"), change.evidence.operation_ids.length
        ? change.evidence.operation_ids.map(function (value) { return el("div", {}, hashChip(value)); })
        : t("None")),
      kv(t("Observation references"), change.evidence.observation_refs.length
        ? change.evidence.observation_refs.map(observationRef)
        : t("None")));

    return el("div", { className: "evidence-grid" }, identity, attribution, evidence);
  }

  function localizationCell(change) {
    if (!change.localization) { return faint("None"); }
    var loc = change.localization;
    var index = loc.edge_index !== null && loc.edge_index !== undefined
      ? loc.edge_index : change.edge_index;
    return el("div", {},
      badge(loc.level, "level"),
      el("div", { className: "cell-sub" },
        revLabel(loc.before_revision) + " → " + revLabel(loc.after_revision)),
      index !== null && index !== undefined
        ? el("button", { type: "button", className: "link-button", dataset: { edge: String(index) } },
          t("Locate on the timeline"))
        : null);
  }

  function changeTable(changes, options) {
    options = options || {};
    if (!changes.length) {
      return empty(options.emptyMessage || t("No semantic changes."), options.emptyTone);
    }
    var headers = [t("Designator"), t("Field"), t("Before"), t("After"),
      t("Authorization"), t("Localization"), t("Evidence")];
    if (options.fulfillment) { headers.push(t("Requirement")); }
    var colCount = headers.length;

    var body = el("tbody", {});
    changes.forEach(function (change) {
      var detailRow = el("tr", { className: "chg-detail", hidden: true },
        el("td", { className: "detail-cell", colspan: String(colCount) }, evidencePanel(change)));
      var toggle = el("button", {
        type: "button", className: "disclosure", "aria-expanded": "false"
      }, t("{0} op · {1} snap", change.evidence.operation_ids.length, change.evidence.snapshot_hashes.length));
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
          el("div", { className: "cell-sub", title: text(change.authorization_basis) },
            codeLabel(change.authorization_basis))),
        el("td", {}, localizationCell(change)),
        el("td", {}, toggle)
      ];
      if (options.fulfillment) {
        cells.push(el("td", {},
          change.fulfillment ? badge(change.fulfillment.status, "fulfill") : faint("—"),
          change.fulfillment
            ? el("div", { className: "cell-sub" }, t("Observed: {0}", valueText(change.fulfillment.observed)))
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
    if (!deltas || !deltas.length) { return empty(t("No changes.")); }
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
    return table([t("Designator"), t("Field"), t("Before"), t("After")], rows);
  }

  function gapList(gaps) {
    if (!gaps.length) {
      return empty(t("The Core Engine reported no evidence gaps."), "pass");
    }
    var list = el("div", { className: "gap-list" });
    gaps.forEach(function (gap) {
      list.appendChild(el("div", { className: "gap", dataset: { severity: gap.severity } },
        el("div", { className: "gap-head" },
          badge(gap.severity, "severity"),
          el("span", Object.assign({ className: "gap-code" }, describeCode(gap.code)), codeLabel(gap.code)),
          el("span", { className: "gap-source" }, codeLabel(gap.source))),
        el("div", { className: "gap-detail" }, diagnostic(gap.detail))));
    });
    return list;
  }

  function operationCard(operation) {
    var details = el("details", { className: "op" });
    details.appendChild(el("summary", {},
      el("span", { className: "op-seq" }, "#" + operation.sequence),
      el("span", { className: "op-action" }, operation.action),
      chip(operation.verified ? t("Verified") : t("Unverified"), operation.verified ? "pass" : "unknown"),
      chip(operation.usable ? t("Usable") : t("Unusable"), operation.usable ? "info" : "unknown"),
      el("span", { className: "op-exec" }, operation.executor)));

    var body = el("div", { className: "op-body" });
    body.appendChild(kv(t("Operation ID"), hashChip(operation.operation_id)));
    body.appendChild(kv(t("Revision edge"),
      revLabel(operation.before_revision) + " → " + revLabel(operation.after_revision)));
    body.appendChild(kv(t("Snapshots"),
      hashChip(operation.before_snapshot), " → ", hashChip(operation.after_snapshot)));
    body.appendChild(kv(t("Entry hash"), hashChip(operation.entry_hash)));
    body.appendChild(kv(t("Observed result"), hashChip(operation.observed_result_hash)));
    body.appendChild(kv(t("Observation"), operation.observation.present
      ? el("span", {}, hashChip(operation.observation.sha256), " ", code(operation.observation.path),
        " ", operation.observation.matches ? chip(t("Hash matches"), "pass") : chip(t("Hash mismatch"), "block"))
      : el("span", {}, chip(t("Missing"), "unknown"), " ", code(operation.observation.path))));
    body.appendChild(kv(t("Verification"), diagnostic(operation.verification_note)));
    body.appendChild(kv(t("Source"), code(operation.source)));
    if (operation.claims.length) {
      var claims = el("div", { className: "op-claims" });
      operation.claims.forEach(function (claim) {
        claims.appendChild(el("div", { className: "op-claim" }, deltaLabel(claim)));
      });
      body.appendChild(kv(t("Claims"), claims));
    } else {
      body.appendChild(kv(t("Claims"), t("None")));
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
      el("span", Object.assign({ className: "gate-word" }, describeCode(o.word)), o.word));
    if (o.exit !== null && o.exit !== undefined) {
      status.appendChild(el("span", { className: "gate-exit" }, t("exit {0}", o.exit)));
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
      kicker: t("Historical Receipt"),
      scope: t("Overall · Core recomputation · frozen revisions"),
      tone: tone("status", overall.status),
      word: overall.status,
      exit: overall.exit_code,
      lines: [
        el("div", { className: "chips" }, overall.reasons.map(function (reason) {
          return el("span", Object.assign({ className: "gate-reason" }, describeCode(reason)), codeLabel(reason));
        })),
        el("div", { className: "chips" },
          chip(overall.evidence_complete ? t("Complete evidence") : t("Evidence incomplete"),
            overall.evidence_complete ? "pass" : "unknown"),
          chip(overall.scope_verified ? t("Verified scope") : t("Scope unverified"),
            overall.scope_verified ? "pass" : "unknown"),
          chip(overall.trace_verified ? t("Verified trace") : t("Trace unverified"),
            overall.trace_verified ? "pass" : "unknown"))
      ],
      subs: [t("Current"), badge(overview.current.status, "status"),
        t("Historical"), badge(overview.history.status, "status"),
        t("Fulfillment"), badge(overview.task_fulfillment.status, "fulfill")]
    }));

    row.appendChild(gate({
      kicker: t("Stored Receipt"),
      scope: t("External claim · checked against recomputation"),
      tone: tone("receipt", receipt.verification),
      word: receipt.verification,
      lines: [el("div", {}, diagnostic(receipt.verification_detail))],
      subs: [t("Stored"),
        chip(receipt.stored.available ? t("Available") : t("Missing"),
          receipt.stored.available ? "info" : "neutral"),
        receipt.stored.available ? t("{0} bytes", receipt.stored.size) : "—"]
    }));

    row.appendChild(gate({
      kicker: t("Working Project"),
      scope: t("At report generation · separate from history"),
      tone: tone("status", working.overall.status),
      word: working.overall.status,
      exit: working.overall.exit_code,
      lines: [
        el("div", { className: "chips" }, badge(working.status, "relation")),
        el("div", {}, diagnostic(working.note))
      ],
      subs: [t("Semantic drift"), boolChip(working.semantic_drift),
        t("Reference"), revLabel(working.reference_revision_id)]
    }));
  }

  function signal(o) {
    var node = el("article", { className: "signal", dataset: { tone: o.tone || "neutral" } });
    node.appendChild(el("div", { className: "signal-top" },
      el("span", { className: "toolbar-label" }, o.label),
      o.tag ? chip(o.tag, o.tone) : null));
    node.appendChild(el("div", Object.assign({
      className: "signal-value" + (o.word ? " signal-value--word" : "")
    }, o.codeValue ? describeCode(o.codeValue) : {}), o.value));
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
        ? (overview.overall.evidence_complete ? t("No unauthorized change confirmed in the recorded revisions.")
          : t("No unauthorized change confirmed in the recorded revisions. Evidence is incomplete."))
        : t("Cannot determine authorization because the approved scope is untrusted.")];
    }
    row.appendChild(signal({
      label: t("Unauthorized changes"),
      value: String(unauthorized.length),
      tone: unauthorized.length ? "block"
        : (scopeTrusted && overview.overall.evidence_complete ? "pass" : "unknown"),
      list: unauthorizedList,
      goto: { goto: "changes", filterAuth: "UNAUTHORIZED" },
      gotoLabel: t("Filter unauthorized changes")
    }));

    var gaps = overview.evidence_gaps;
    var counts = { BLOCKING: 0, DEGRADED: 0, INFO: 0 };
    gaps.forEach(function (gap) {
      counts[gap.severity] = (counts[gap.severity] || 0) + 1;
    });
    var gapTone = counts.BLOCKING ? "block"
      : (counts.DEGRADED ? "unknown" : (gaps.length ? "info" : "pass"));
    row.appendChild(signal({
      label: t("Evidence gaps"),
      value: String(gaps.length),
      tone: gapTone,
      list: [t("{0} blocking · {1} degraded · {2} info", counts.BLOCKING, counts.DEGRADED, counts.INFO)]
        .concat(gaps.slice(0, 3).map(function (gap) {
          return el("span", Object.assign({ className: "mono" }, describeCode(gap.code)), codeLabel(gap.code));
        })),
      goto: { goto: "overview", target: "overview-gaps-block" },
      gotoLabel: t("View evidence gaps")
    }));

    var scope = overview.scope_trust;
    row.appendChild(signal({
      label: t("Scope trust"),
      value: codeLabel(scope.state),
      codeValue: scope.state,
      word: true,
      tone: tone("scope", scope.state),
      list: [
        scope.problem ? diagnostic(scope.problem) : t("No scope problems reported"),
        t("Pins: {0}", pins.supplied ? (pins.origin || t("Origin unspecified")) : t("Not supplied")),
        pins.origin === "fixture-simulated-owner" ? t("Demo fixture · simulated Owner approval") : null
      ],
      goto: { goto: "intent" },
      gotoLabel: t("View Intent & Scope")
    }));

    var trace = overview.trace_trust;
    row.appendChild(signal({
      label: t("Trace trust"),
      value: codeLabel(trace.state),
      codeValue: trace.state,
      word: true,
      tone: tone("trace", trace.state),
      list: [
        t("Verified edges: {0} / {1}", trace.verified_edges, trace.required_edges),
        t("Operations: {0} recorded · {1} usable", trace.operations, trace.usable_operations)
      ],
      goto: { goto: "timeline" },
      gotoLabel: t("View Flight Timeline")
    }));
  }

  /* ---------- identity, questions, notices ---------- */

  function renderIdentity() {
    $("snapshot-text").textContent = t("Static snapshot · generated {0} · no ongoing monitoring", data.generated_at);
    $("review-title").textContent = data.task.task_id + " · " + data.run.run_id;
    $("review-objective").textContent = data.intent.objective || t("No objective recorded.");
    var meta = clear($("review-meta"));
    function item(label, value) {
      meta.appendChild(el("li", {}, label + " ", el("b", {}, value)));
    }
    item(t("Project"), data.task.project_id);
    item(t("Executor"), data.run.executor);
    item(t("Revisions"), String(data.timeline.revisions.length));
    item(t("Revision edges"), String(data.timeline.edges.length));
    item(t("Operations"), String(data.run.operation_count));
    item(t("Run created"), data.run.created_at);
    item(t("Schema"), data.schema);
  }

  function renderQuestions() {
    var overview = data.overview;
    $("q-requested").textContent = data.intent.objective || t("No objective recorded.");
    $("q-executed").textContent = t("Revisions: {0}. Recorded operations: {1}. Final semantic changes: {2}.", data.timeline.revisions.length, data.run.operation_count, data.intent_scope.final_semantic_delta.length);

    var unauthorized = overview.unauthorized_changes.length;
    if (unauthorized) {
      $("q-unauthorized").textContent = t("Unauthorized changes confirmed by the Core Engine: {0}.", unauthorized);
    } else if (overview.working_project.status === "SEMANTIC_DRIFT") {
      $("q-unauthorized").textContent = t("No unauthorized change was confirmed in the recorded revisions. The working project has drifted since the last recorded revision.");
    } else if (overview.scope_trust.state === "TRUSTED") {
      $("q-unauthorized").textContent = overview.overall.evidence_complete
        ? t("No unauthorized change was confirmed.")
        : t("No unauthorized change was confirmed. Evidence is incomplete.");
    } else {
      $("q-unauthorized").textContent = t("Cannot determine authorization because the approved scope is untrusted.");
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
      $("q-located").textContent = t("Attribution: {0}. Revision interval ends at: {1}.", levels.map(codeLabel).join(" / "), revisions.join(", "));
    } else if (overview.evidence_gaps.length) {
      $("q-located").textContent = t("No unauthorized change was confirmed. See Evidence gaps ({0}).", overview.evidence_gaps.length);
    } else {
      $("q-located").textContent = t("No issue was introduced in the recorded revisions.");
    }
  }

  function renderNotices() {
    var notices = [];
    var overview = data.overview;
    if (data.receipt.verification === "MISMATCH") {
      notices.push(["BLOCKING", t("Stored receipt mismatch"),
        t("The stored receipt differs from the one recomputed with the recorded revisions and Owner pins. The verdict below comes from recomputation. The stored claim is untrusted.")]);
    } else if (data.receipt.verification === "INVALID") {
      notices.push(["BLOCKING", t("Unreadable stored receipt"),
        t("The stored receipt is invalid JSON. The verdict below comes from recomputation.")]);
    } else if (data.receipt.verification === "MISSING") {
      notices.push(["INFO", t("Stored receipt missing"),
        t("There is no stored receipt for this run. The report is recomputed from the recorded revisions and Owner pins.")]);
    }
    if (overview.scope_trust.state !== "TRUSTED") {
      notices.push(["BLOCKING", t("Untrusted approved scope"),
        overview.scope_trust.problem ? diagnostic(overview.scope_trust.problem)
          : t("No independently pinned approved scope is available.")]);
    }
    if (overview.trace_trust.state === "UNVERIFIED") {
      notices.push(["DEGRADED", t("Operation trace could not be verified"),
        t("Operation evidence could not be verified against the supplied trace head. Attribution may remain at INTERVAL.")]);
    } else if (overview.trace_trust.state === "NOT_SUPPLIED") {
      notices.push(["DEGRADED", t("Operation trace unavailable"),
        t("There is no externally pinned trace head. Attribution may remain at INTERVAL.")]);
    }
    if (overview.working_project.status === "SEMANTIC_DRIFT") {
      notices.push(["BLOCKING", t("Working project drift"),
        t("The working project differs semantically from the last recorded revision. The historical receipt stays frozen. The working verdict reflects the project at report generation.")]);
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
    set("overview", t("Gaps: {0}", data.overview.evidence_gaps.length));
    set("intent", summary.approved_changes + " / " + summary.required_changes,
      t("Approved / required changes"));
    set("timeline", t("Edges: {0}", data.timeline.edges.length));
    set("changes", String(data.changes.length));
    set("receipt", codeLabel(data.receipt.verification), data.receipt.verification);
  }

  /* ---------- overview ---------- */

  function scopeTrustBlock(scope) {
    var block = el("div", {});
    block.appendChild(kv(t("State"), badge(scope.state, "scope"),
      scope.problem ? " " + diagnostic(scope.problem) : ""));
    block.appendChild(kv(t("Scope supplied"), boolChip(scope.scope_supplied)));
    block.appendChild(kv(t("Pinned digest"), hashChip(scope.pinned_scope_hash)));
    block.appendChild(kv(t("Local digest"), hashChip(scope.scope_hash)));
    block.appendChild(kv(t("Pin matches"), boolChip(scope.pin_matches)));
    block.appendChild(kv(t("Approver"), text(scope.approver)));
    block.appendChild(kv(t("Approver separate from executor"), boolChip(scope.approver_separated)));
    block.appendChild(kv(t("Intent bound"), boolChip(scope.intent_bound)));
    block.appendChild(kv(t("Baseline bound"), boolChip(scope.baseline_bound)));
    block.appendChild(kv(t("Requirements"), badge(scope.requirements.state, "scope"),
      scope.requirements.problem ? " " + diagnostic(scope.requirements.problem) : ""));
    block.appendChild(kv(t("Requirements pin matches"),
      boolChip(scope.requirements.pin_matches)));
    return block;
  }

  function traceTrustBlock(trace) {
    var block = el("div", {});
    block.appendChild(kv(t("State"), badge(trace.state, "trace"),
      trace.problem ? " " + diagnostic(trace.problem) : ""));
    block.appendChild(kv(t("External trace head"), hashChip(trace.expected_head)));
    block.appendChild(kv(t("Recorded hint"), hashChip(trace.recorded_head_hint)));
    block.appendChild(kv(t("Registry"), trace.registry_supplied
      ? t("{0} operation IDs", trace.registry_entries) : t("Not supplied")));
    block.appendChild(kv(t("Operations"), t("{0} recorded / {1} usable", trace.operations, trace.usable_operations)));
    block.appendChild(kv(t("Edges"), t("{0} verified / {1} required", trace.verified_edges, trace.required_edges)));
    block.appendChild(kv(t("Observation problems"), trace.observation_problems.length
      ? bulletList(trace.observation_problems.map(diagnostic)) : t("None")));
    return block;
  }

  function verdictDetail(label, verdict) {
    var node = el("div", {});
    node.appendChild(kv(label, badge(verdict.status, "status"),
      t(" · Violations: {0} · Unknown: {1}", verdict.violations.length, verdict.unknown.length)));
    if (verdict.violations.length) {
      node.appendChild(subhead(t("Violations")));
      node.appendChild(deltaTable(verdict.violations));
    }
    if (verdict.unknown.length) {
      node.appendChild(subhead(t("Unknown")));
      node.appendChild(bulletList(verdict.unknown.map(diagnostic)));
    }
    return node;
  }

  function renderOverview() {
    var overview = data.overview;

    var verdicts = clear($("overview-verdicts"));
    verdicts.appendChild(kv(t("Overall (historical recomputation)"), badge(overview.overall.status, "status"),
      " " + overview.overall.reasons.map(codeLabel).join(", ")));
    verdicts.appendChild(kv(t("Exit code"), el("span", { className: "mono" },
      String(overview.overall.exit_code))));
    verdicts.appendChild(kv(t("Evidence complete"),
      boolChip(overview.overall.evidence_complete)));
    verdicts.appendChild(kv(t("Scope verified"),
      boolChip(overview.overall.scope_verified)));
    verdicts.appendChild(kv(t("Trace verified"),
      boolChip(overview.overall.trace_verified)));
    verdicts.appendChild(verdictDetail(t("Current (baseline → final revision)"), overview.current));
    verdicts.appendChild(verdictDetail(t("Historical (all revision edges)"), overview.history));

    var trust = clear($("overview-trust"));
    var scopeCol = el("div", {});
    scopeCol.appendChild(subhead(t("Approved scope")));
    scopeCol.appendChild(scopeTrustBlock(overview.scope_trust));
    var traceCol = el("div", {});
    traceCol.appendChild(subhead(t("Operation trace")));
    traceCol.appendChild(traceTrustBlock(overview.trace_trust));
    trust.appendChild(el("div", { className: "edge-cols" }, scopeCol, traceCol));

    var fulfillment = clear($("overview-fulfillment"));
    fulfillment.appendChild(kv(t("Status"), badge(overview.task_fulfillment.status, "fulfill")));
    if (overview.task_fulfillment.required.length) {
      fulfillment.appendChild(table([t("Required change"), t("Status"), t("Observed")],
        overview.task_fulfillment.required.map(function (outcome) {
          return el("tr", {},
            el("td", { className: "cell-strong" }, deltaLabel(outcome.change)),
            el("td", {}, badge(outcome.status, "fulfill")),
            el("td", { className: "mono" }, valueText(outcome.observed)));
        })));
    } else {
      fulfillment.appendChild(empty(t("This task declares no required changes.")));
    }
    if (overview.task_fulfillment.unknown.length) {
      fulfillment.appendChild(kv(t("Unknown"), bulletList(overview.task_fulfillment.unknown.map(diagnostic))));
    }

    var working = overview.working_project;
    var workingNode = clear($("overview-working"));
    workingNode.appendChild(kv(t("Relationship"), badge(working.status, "relation"), " " + diagnostic(working.note)));
    workingNode.appendChild(kv(t("Historical Receipt"), badge(overview.overall.status, "status"),
      t(" · based on frozen revisions")));
    workingNode.appendChild(kv(t("Working project verdict"), badge(working.overall.status, "status"),
      " " + working.overall.reasons.map(codeLabel).join(", ")));
    workingNode.appendChild(kv(t("Semantic drift"), boolChip(working.semantic_drift)));
    workingNode.appendChild(kv(t("Reference revision"), revLabel(working.reference_revision_id)));
    workingNode.appendChild(kv(t("Reference snapshot"), hashChip(working.reference_snapshot)));
    workingNode.appendChild(kv(t("Working snapshot"), hashChip(working.working_snapshot)));
    workingNode.appendChild(kv(t("Working semantic hash"), hashChip(working.working_semantic_hash)));
    if (working.verdict.violations.length) {
      workingNode.appendChild(subhead(t("Working project violations")));
      workingNode.appendChild(deltaTable(working.verdict.violations));
    }
    if (working.unknown.length) {
      workingNode.appendChild(kv(t("Unknown"), bulletList(working.unknown.map(diagnostic))));
    }

    var unauthorizedNode = clear($("overview-unauthorized"));
    $("overview-unauthorized-meta").textContent =
      t("{0} items", overview.unauthorized_changes.length);
    if (overview.unauthorized_changes.length) {
      unauthorizedNode.appendChild(changeTable(overview.unauthorized_changes));
    } else if (overview.scope_trust.state === "TRUSTED") {
      unauthorizedNode.appendChild(empty(overview.overall.evidence_complete
        ? t("No unauthorized change confirmed in the recorded revisions.")
        : t("No unauthorized change confirmed in the recorded revisions. Evidence is incomplete."),
        overview.overall.evidence_complete ? "pass" : "neutral"));
    } else {
      unauthorizedNode.appendChild(empty(t("Cannot determine whether there were unauthorized changes because the approved scope is untrusted."), "block"));
    }

    var gapsNode = clear($("overview-gaps"));
    $("overview-gaps-meta").textContent = t("{0} items", overview.evidence_gaps.length);
    gapsNode.appendChild(gapList(overview.evidence_gaps));

    var run = clear($("overview-run"));
    run.appendChild(kv(t("Task"), el("span", { className: "mono" }, data.task.task_id)));
    run.appendChild(kv(t("Run"), el("span", { className: "mono" }, data.run.run_id)));
    run.appendChild(kv(t("Project"), el("span", { className: "mono" }, data.task.project_id)));
    run.appendChild(kv(t("Executor"), text(data.run.executor)));
    run.appendChild(kv(t("Run created"), text(data.run.created_at)));
    run.appendChild(kv(t("Revisions"), String(data.run.revision_count)));
    run.appendChild(kv(t("Operations"), String(data.run.operation_count)));
    run.appendChild(kv(t("Generated"), text(data.generated_at)));
    run.appendChild(kv(t("Baseline matches"),
      boolChip(data.task.baseline_matches)));
    run.appendChild(kv(t("Baseline snapshot"), hashChip(data.task.baseline_snapshot_hash)));
    run.appendChild(kv(t("Task path"), code(data.source.task_path)));
    run.appendChild(kv(t("Run path"), code(data.source.run_path)));
    run.appendChild(kv(t("Pins path"), data.source.pins_path ? code(data.source.pins_path) : t("Not supplied")));
    run.appendChild(kv(t("Registry path"),
      data.source.registry_path ? code(data.source.registry_path) : t("Not supplied")));
    run.appendChild(kv(t("Receipt path"),
      data.source.receipt_path ? code(data.source.receipt_path) : t("None")));
    run.appendChild(kv(t("Pins origin"),
      data.source.pin_origin ? code(data.source.pin_origin) : t("None")));
    run.appendChild(kv(t("Receipt origin"), badge(data.source.receipt_origin, "receipt")));
  }

  /* ---------- intent & scope ---------- */

  function renderIntent() {
    var intent = data.intent_scope;

    var objective = clear($("intent-objective"));
    objective.appendChild(kv(t("Task"), el("span", { className: "mono" }, data.task.task_id)));
    objective.appendChild(kv(t("Project"), el("span", { className: "mono" }, data.task.project_id)));
    objective.appendChild(kv(t("Objective"), text(data.intent.objective)));
    objective.appendChild(kv(t("Executor"), text(data.task.executor)));
    objective.appendChild(kv(t("Acceptance fields"), data.intent.acceptance_fields.join(", ")));
    objective.appendChild(kv(t("Intent hash"), hashChip(data.intent.intent_hash)));

    var scope = clear($("intent-scope-trust"));
    scope.appendChild(kv(t("Approved scope"), badge(intent.approved_scope.state, "scope"),
      intent.approved_scope.problem ? " " + diagnostic(intent.approved_scope.problem) : ""));
    scope.appendChild(kv(t("Approved scope available"),
      boolChip(intent.approved_scope.available)));
    scope.appendChild(kv(t("Pin matches"),
      boolChip(intent.approved_scope.pin_matches)));
    scope.appendChild(kv(t("Approver"), text(intent.approved_scope.approver)));
    scope.appendChild(kv(t("Required changes"), badge(intent.required_changes.state, "scope"),
      intent.required_changes.problem ? " " + diagnostic(intent.required_changes.problem) : ""));
    scope.appendChild(kv(t("Requirements declared"),
      boolChip(intent.required_changes.declared)));
    scope.appendChild(kv(t("Requirements pin matches"),
      boolChip(intent.required_changes.pin_matches)));
    scope.appendChild(kv(t("Requirements approver"), text(intent.required_changes.approver)));

    $("intent-approved-meta").textContent = t("{0} items", intent.approved_scope.changes.length);
    clear($("intent-approved")).appendChild(changeTable(intent.approved_scope.changes, {
      emptyMessage: intent.approved_scope.available
        ? t("The approved scope contains no changes.") : t("No approved scope is available."),
      emptyTone: intent.approved_scope.available ? null : "block"
    }));

    $("intent-required-meta").textContent = t("{0} items", intent.required_changes.changes.length);
    clear($("intent-required")).appendChild(changeTable(intent.required_changes.changes, {
      fulfillment: true,
      emptyMessage: intent.required_changes.declared
        ? t("No required changes were declared.") : t("This task declares no required changes.")
    }));

    $("intent-final-meta").textContent = t("{0} items", intent.final_semantic_delta.length);
    clear($("intent-final")).appendChild(changeTable(intent.final_semantic_delta, {
      emptyMessage: t("There is no semantic delta between the baseline and the final revision.")
    }));

    var unfulfilled = clear($("intent-unfulfilled"));
    if (intent.unfulfilled_requirements.length) {
      unfulfilled.appendChild(table([t("Requirement"), t("Status"), t("Observed")],
        intent.unfulfilled_requirements.map(function (item) {
          return el("tr", {},
            el("td", { className: "cell-strong" }, deltaLabel(item.change)),
            el("td", {}, badge(item.status, "fulfill")),
            el("td", { className: "mono" }, valueText(item.observed)));
        })));
    } else {
      unfulfilled.appendChild(empty(t("All declared requirements have been fulfilled."), "pass"));
    }

    var unauthorized = clear($("intent-unauthorized"));
    if (intent.unauthorized_changes.length) {
      unauthorized.appendChild(changeTable(intent.unauthorized_changes));
    } else {
      unauthorized.appendChild(empty(t("No unauthorized change confirmed in the recorded revisions."), "pass"));
    }
  }

  /* ---------- flight timeline ---------- */

  function tapeNode(revision) {
    var files = Object.keys(revision.files || {});
    var node = el("div", { className: "tape-node" },
      el("div", { className: "tape-node-head" },
        el("span", { className: "tape-label" }, revision.label),
        boolChip(revision.comparable, t("Comparable"), t("Incomparable"))),
      hashLine(t("Revision"), revision.revision_id),
      hashLine(t("Snapshot"), revision.snapshot_hash),
      hashLine(t("Semantic"), revision.semantic_hash));
    if (files.length) {
      var details = el("details", { className: "tape-files" },
        el("summary", {}, t("{0} native files", files.length)));
      files.forEach(function (name) {
        details.appendChild(kv(name, hashChip(revision.files[name])));
      });
      node.appendChild(details);
    }
    if (revision.unknown && revision.unknown.length) {
      node.appendChild(el("div", { className: "cell-sub" }, t("Unknown: {0}", revision.unknown.map(diagnostic).join(" · "))));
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
        title: edge.gaps.map(function (gap) { return codeLabel(gap.severity) + " · " + codeLabel(gap.code); }).join(" | ")
      }));
    }
    var levels = new Set(edge.changes.filter(function (change) { return change.localization; })
      .map(function (change) { return change.localization.level; }));
    (GAP_ATTRIBUTIONS.get(edge.to.revision_id) || []).forEach(function (entry) {
      levels.add(entry.level);
    });
    var meta = el("div", { className: "tape-meta" },
      el("span", {}, t("Changes: {0}", edge.changes.length)),
      el("span", {}, t("Operations: {0}", edge.operations.length)),
      edge.gaps.length ? el("span", {}, t("Gaps: {0}", edge.gaps.length)) : null);
    levels.forEach(function (level) { meta.appendChild(badge(level, "level")); });
    return el("div", { className: "tape-edge" },
      el("div", { className: "tape-bar" }, segs, el("span", { className: "tape-arrow" }, "▸")),
      meta);
  }

  function tapeLegend() {
    return el("div", { className: "tape-legend" },
      el("span", {}, el("i", { dataset: { auth: "APPROVED" } }), codeLabel("APPROVED")),
      el("span", {}, el("i", { dataset: { auth: "UNAUTHORIZED" } }), codeLabel("UNAUTHORIZED")),
      el("span", {}, el("i", { dataset: { auth: "UNKNOWN" } }), t("UNKNOWN authorization")),
      el("span", {}, el("i", { className: "gap" }), t("Evidence gap")),
      el("span", { className: "faint" },
        t("Each segment represents one change introduced in the revision interval. Color follows changes[].authorization.")));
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
        el("span", { className: "edge-counts" }, t("Edge {0} · Changes: {1} · Operations: {2}", edge.index, edge.changes.length, edge.operations.length) +
          (filtered ? t(" · {0} after filtering", changes.length) : ""))),
      el("div", { className: "edge-badges" },
        chip(t("Verified operation: {0}", verified ? t("Yes") : t("No")), verified ? "pass" : "unknown"),
        edge.gaps.length
          ? chip(t("{0} edge gaps", edge.gaps.length), "unknown")
          : chip(t("No edge gaps"), "pass"))));

    var left = el("div", {});
    left.appendChild(subhead(t("Changes")));
    left.appendChild(changes.length
      ? changeTable(changes)
      : empty(filtered ? t("No changes in this interval match the filters.") : t("No semantic changes were observed in this revision interval.")));

    var right = el("div", {});
    right.appendChild(subhead(t("Operation evidence")));
    if (edge.operations.length) {
      edge.operations.forEach(function (operation) { right.appendChild(operationCard(operation)); });
    } else {
      right.appendChild(empty(t("No operation record is anchored to this revision interval.")));
    }

    var body = el("div", { className: "edge-body" },
      el("div", { className: "edge-cols" }, left, right));
    if (edge.gaps.length) {
      var gapBox = el("div", {});
      gapBox.appendChild(subhead(t("Edge evidence gaps")));
      gapBox.appendChild(gapList(edge.gaps));
      body.appendChild(gapBox);
    }
    (GAP_ATTRIBUTIONS.get(edge.to.revision_id) || []).forEach(function (entry) {
      body.appendChild(kv(t("Evidence gap attribution"), badge(entry.level, "level"),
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
      ? t("{0} / {1} changes", shown, total)
      : t("Changes: {0}", total);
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
    $("change-count").textContent = t("{0} / {1} changes", filtered.length, data.changes.length);
    clear($("change-list")).appendChild(changeTable(filtered, {
      emptyMessage: t("No semantic changes match the filters.")
    }));
  }

  /* ---------- design receipt ---------- */

  function anchorRow(name, computed, pinned, state) {
    var stateChip;
    if (pinned === null || pinned === undefined) {
      stateChip = chip(t("Pin not supplied"), "neutral");
    } else if (state === null || state === undefined) {
      stateChip = chip(t("Unavailable"), "neutral");
    } else {
      stateChip = chip(state ? t("Matching pin") : t("Pin mismatch"), state ? "pass" : "block");
    }
    return el("div", { className: "anchor" },
      el("span", { className: "anchor-name" }, name),
      el("span", {}, el("span", { className: "cell-sub" }, t("Computed ")), hashChip(computed)),
      el("span", {}, el("span", { className: "cell-sub" }, t("Pinned ")), hashChip(pinned)),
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
      ? t("Stored receipt available") : t("Stored receipt missing");

    var verify = clear($("receipt-verification"));
    var main = el("div", {},
      el("div", { className: "toolbar-label" }, t("Stored claim compared with recomputation")),
      el("div", Object.assign({ className: "verify-word" }, describeCode(receipt.verification)), receipt.verification),
      el("p", { className: "verify-detail" }, diagnostic(receipt.verification_detail)));
    if (receipt.verification_note) {
      main.appendChild(el("p", { className: "verify-note" }, t("Selection note: {0}", diagnostic(receipt.verification_note))));
    }
    if (receipt.note) {
      main.appendChild(el("p", { className: "verify-note" }, diagnostic(receipt.note)));
    }
    var side = el("div", {});
    side.appendChild(kv(t("Stored Receipt"), receipt.stored.available
      ? el("span", {}, code(receipt.stored.path), " · " + t("{0} bytes", receipt.stored.size))
      : faint("Unavailable")));
    side.appendChild(kv(t("Parse error"), receipt.stored.parse_error
      ? diagnostic(receipt.stored.parse_error) : t("None")));
    side.appendChild(kv(t("Core recomputed verdict"),
      badge(receipt.recomputed.document.overall.status, "status")));
    side.appendChild(kv(t("Recomputed size"), t("{0} bytes", receipt.recomputed.size)));
    verify.appendChild(el("div", {
      className: "verify", dataset: { tone: tone("receipt", receipt.verification) }
    }, main, side));

    var equal = receipt.stored.sha256
      ? receipt.stored.sha256 === receipt.recomputed.sha256 : null;
    var hashes = clear($("receipt-hashes"));
    hashes.appendChild(el("div", { className: "compare" },
      el("div", { className: "compare-card" },
        el("span", { className: "toolbar-label" }, t("Stored · External claim")),
        receipt.stored.sha256 ? hashChip(receipt.stored.sha256) : faint("Unavailable"),
        el("span", { className: "cell-sub" },
          receipt.stored.available ? t("{0} bytes", receipt.stored.size) : "—")),
      el("div", { className: "compare-mid" }, equal === null ? "?" : (equal ? "=" : "≠")),
      el("div", { className: "compare-card" },
        el("span", { className: "toolbar-label" }, t("Recomputed · This check")),
        hashChip(receipt.recomputed.sha256),
        el("span", { className: "cell-sub" }, t("{0} bytes", receipt.recomputed.size)))));
    hashes.appendChild(kv(t("Byte-identical"), equal === null
      ? faint("Cannot compare without the stored SHA-256.")
      : boolChip(equal)));

    var anchors = clear($("receipt-anchors"));
    anchors.appendChild(el("div", { className: "anchor anchor--head" },
      el("span", { className: "anchor-name" }, t("Anchor")),
      el("span", {}, t("Computed")),
      el("span", {}, t("Pinned")),
      el("span", { className: "anchor-state" }, t("State"))));
    anchors.appendChild(anchorRow(t("Scope hash"), receipt.anchors.scope_hash,
      receipt.anchors.pinned_scope_hash, data.overview.scope_trust.pin_matches));
    anchors.appendChild(anchorRow(t("Requirements hash"), receipt.anchors.requirements_hash,
      receipt.anchors.pinned_requirements_hash,
      data.intent_scope.required_changes.pin_matches));
    anchors.appendChild(anchorRow(t("Trace head"), receipt.anchors.trace_head,
      receipt.anchors.pinned_trace_head, receipt.anchors.trace_verified));
    anchors.appendChild(kv(t("Trace anchor"), hashChip(receipt.anchors.trace_anchor)));

    var recheck = clear($("receipt-recheck"));
    if (receipt.independent_recheck) {
      recheck.appendChild(el("div", { className: "term-head" },
        el("span", { className: "small muted" },
          t("Run this command in the same revision checkout to recompute the receipt from evidence.")),
        el("button", {
          type: "button", className: "link-button",
          dataset: { copy: receipt.independent_recheck.display }
        }, t("Copy command"))));
      recheck.appendChild(el("pre", { className: "term" }, receipt.independent_recheck.display));
    } else {
      recheck.appendChild(empty(t("No stored receipt is available for independent recheck.")));
    }

    $("receipt-sources-meta").textContent = t("Sources: {0} · Read only: {1}", evidence.sources.length, evidence.read_only ? t("Yes") : t("No"));
    var sources = clear($("receipt-sources"));
    sources.appendChild(table([t("Source"), t("Kind"), t("Trust"), t("Present"),
      "SHA-256", t("Note")],
      evidence.sources.map(function (source) {
        return el("tr", {},
          el("td", {}, code(source.id)),
          el("td", { title: source.kind }, codeLabel(source.kind)),
          el("td", {}, badge(source.trust, "trust")),
          el("td", {}, boolChip(source.present)),
          el("td", {}, hashChip(source.sha256)),
          el("td", { className: "cell-sub" }, diagnostic(source.note)));
      })));

    var pins = evidence.pins;
    var pinsNode = clear($("receipt-pins"));
    pinsNode.appendChild(el("div", { className: "chips" },
      pins.supplied ? chip(t("Pins supplied"), "pass") : chip(t("No pins supplied"), "unknown"),
      pins.supplied && pins.origin ? chip(pins.origin, "info") : null));
    pinsNode.appendChild(kv(t("Supplied"), boolChip(pins.supplied)));
    pinsNode.appendChild(kv(t("Origin"), pins.origin ? code(pins.origin) : faint("Unspecified")));
    pinsNode.appendChild(kv(t("Schema"), code(pins.schema)));
    pinsNode.appendChild(kv(t("Pins path"), pins.path ? code(pins.path) : "—"));
    pinsNode.appendChild(kv(t("Registry path"), pins.registry_path ? code(pins.registry_path) : "—"));
    pinsNode.appendChild(kv(t("Pins SHA-256"), hashChip(pins.sha256)));
    pinsNode.appendChild(kv(t("Invalid entries"), pins.invalid && pins.invalid.length
      ? bulletList(pins.invalid) : t("None")));
    pinsNode.appendChild(kv(t("Pins input source"), badge(evidence.report_inputs.pins_source, "receipt")));

    var inputs = clear($("receipt-inputs"));
    inputs.appendChild(kv(t("Adapter"), code(evidence.coverage.adapter)));
    inputs.appendChild(kv(t("Boundary"), diagnostic(evidence.coverage.boundary)));
    inputs.appendChild(kv(t("Declared fields"), evidence.coverage.fields.join(", ")));
    inputs.appendChild(kv(t("Read only"), boolChip(evidence.read_only)));
    inputs.appendChild(kv(t("Explicit run selection"),
      boolChip(evidence.report_inputs.run_explicit)));
    inputs.appendChild(kv(t("Receipt origin"), badge(evidence.report_inputs.receipt_origin, "receipt")));
    inputs.appendChild(kv(t("Pins source"), badge(evidence.report_inputs.pins_source, "receipt")));
    inputs.appendChild(kv(t("Working project included"),
      boolChip(evidence.report_inputs.working_project_included)));

    clear($("receipt-limitations")).appendChild(bulletList(data.limitations.map(diagnostic)));

    $("receipt-raw").textContent = JSON.stringify(data, null, 2);
    $("receipt-stored-raw").textContent = receipt.stored.document
      ? JSON.stringify(receipt.stored.document, null, 2) : t("Unavailable");
    $("receipt-recomputed-raw").textContent = JSON.stringify(receipt.recomputed.document, null, 2);

    var legend = clear($("receipt-legend"));
    legend.appendChild(subhead(t("Evidence trust")));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("OWNER_PIN", "trust", t("External Owner pins and registry are the sole authority for authorization.")),
      legendRow("LOCAL_WORKSPACE", "trust", t("Task and run evidence can be used for recomputation. Authorization depends on external pins.")),
      legendRow("UNTRUSTED_HINT", "trust", t("Workspace hints such as approval/pins.json and trace.head have no authority as trust anchors.")),
      legendRow("CALLER_SUPPLIED", "trust", t("Content explicitly supplied by the caller, such as a receipt."))));
    legend.appendChild(subhead(t("Verdict")));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("PASS", "status", t("Evidence is complete and no violations were found.")),
      legendRow("BLOCK", "status", t("A violation or inconsistency was confirmed.")),
      legendRow("UNKNOWN", "status", t("Insufficient evidence to reach a verdict."))));
    legend.appendChild(subhead(t("Authorization")));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("APPROVED", "auth", t("The Core Engine found the change within the approved scope.")),
      legendRow("UNAUTHORIZED", "auth", t("The Core Engine found an unauthorized change.")),
      legendRow("UNKNOWN", "auth", t("Authorization is undetermined when the approval source is untrusted."))));
    legend.appendChild(subhead(t("Localization")));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("OPERATION", "level", t("The change is attributable to a verified operation.")),
      legendRow("INTERVAL", "level", t("The change is attributable to a revision interval only.")),
      legendRow("UNKNOWN", "level", t("No revision interval or operation could be attributed."))));
    legend.appendChild(subhead(t("Gap severity")));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("BLOCKING", "severity", t("Trust could not be established or an inconsistency was confirmed.")),
      legendRow("DEGRADED", "severity", t("Evidence is incomplete and can result in UNKNOWN.")),
      legendRow("INFO", "severity", t("Informational notice."))));
    legend.appendChild(subhead(t("Receipt verification")));
    legend.appendChild(el("div", { className: "legend" },
      legendRow("MATCH", "receipt", t("The stored and recomputed receipt bytes are identical.")),
      legendRow("MISMATCH", "receipt", t("The stored receipt differs from the result for the current evidence and pins.")),
      legendRow("MISSING", "receipt", t("No stored receipt exists.")),
      legendRow("INVALID", "receipt", t("The stored receipt is invalid JSON.")),
      legendRow("NOT_CHECKED", "receipt", t("No pinned scope was available for recomputation."))));
  }

  function renderFooter() {
    $("footer-schema").textContent = data.schema + " · " + data.generator.name + " " +
      data.generator.version + t(" · Generated {0}", data.generated_at);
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
        reveal.textContent = showing ? t("Show") : t("Hide");
        reveal.setAttribute("aria-expanded", showing ? "false" : "true");
        reveal.title = showing ? t("Show full value") : t("Hide full value");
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
      navigator.clipboard.writeText(value).then(function () { done(t("Copied")); },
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
      done(document.execCommand(t("Copy")) ? t("Copied") : t("Copy failed"));
    } catch (ignored) {
      done(t("Copy failed"));
    }
    document.body.removeChild(area);
    previousFocus.focus({ preventScroll: true });
  }

  function isDark() {
    var pinned = document.documentElement.getAttribute("data-theme");
    return pinned ? pinned === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
  }

  function renderThemeControl() {
    var button = $("theme-toggle");
    var dark = isDark();
    button.setAttribute("aria-pressed", dark ? "true" : "false");
    button.textContent = dark ? t("Light theme") : t("Dark theme");
  }

  function localizeTemplate() {
    for (var node of document.querySelectorAll("[data-i18n]")) {
      node.textContent = t(node.dataset.i18n);
    }
    for (var label of document.querySelectorAll("[data-i18n-label]")) {
      label.setAttribute("aria-label", t(label.dataset.i18nLabel));
    }
    for (var input of document.querySelectorAll("[data-i18n-placeholder]")) {
      input.placeholder = t(input.dataset.i18nPlaceholder);
    }
    for (var button of document.querySelectorAll(".seg button:not([data-i18n])")) {
      var codeValue = button.dataset.level || button.dataset.auth;
      button.textContent = codeLabel(codeValue);
      button.title = codeValue;
    }
    for (var option of $("change-field").options) {
      if (option.value !== "ALL") { option.textContent = fieldLabel(option.value); }
    }
    if (defaultTitle) {
      document.title = t("EDA Sentinel Review · {0} / {1}", data.task.task_id, data.run.run_id);
    }
  }

  function renderReview() {
    localizeTemplate();
    renderThemeControl();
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
  }

  function disclosureStates(selector, attribute) {
    return Array.from(document.querySelectorAll(selector), function (node) {
      return node.getAttribute(attribute);
    });
  }

  function restoreDisclosures(selector, states) {
    document.querySelectorAll(selector).forEach(function (node, index) {
      if (states[index] === "true") { node.click(); }
    });
  }

  function switchLanguage(next) {
    var drawers = disclosureStates(".disclosure", "aria-expanded");
    var hashes = disclosureStates("[data-reveal]", "aria-expanded");
    var details = disclosureStates("details", "open");
    var tab = document.querySelector('[data-tab][aria-selected="true"]').dataset.tab;
    language = next;
    document.documentElement.lang = language;
    renderReview();
    document.querySelectorAll("details").forEach(function (node, index) {
      node.open = details[index] === "";
    });
    restoreDisclosures(".disclosure", drawers);
    restoreDisclosures("[data-reveal]", hashes);
    activateTab(tab);
  }

  language = initialLanguage();
  document.documentElement.lang = language;
  $("language-select").value = language;
  $("language-select").addEventListener("change", function (event) { switchLanguage(event.target.value); });
  $("theme-toggle").addEventListener("click", function () {
    document.documentElement.setAttribute("data-theme", isDark() ? "light" : "dark");
    renderThemeControl();
  });
  renderReview();
  setupTabs();
  setupFilters();
  setupGlobalActions();
})();
