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
  var REVISION_LABELS = {};
  data.timeline.revisions.forEach(function (revision) {
    REVISION_LABELS[revision.revision_id] = revision.label;
  });

  function $(id) { return document.getElementById(id); }

  function el(tag, attrs) {
    var node = document.createElement(tag);
    var children = Array.prototype.slice.call(arguments, 2);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "className") { node.className = value; }
        else if (key === "text") { node.textContent = value; }
        else if (key === "dataset") { Object.keys(value).forEach(function (name) { node.dataset[name] = value[name]; }); }
        else if (key === "onClick") { node.addEventListener("click", value); }
        else if (value === true) { node.setAttribute(key, ""); }
        else { node.setAttribute(key, String(value)); }
      });
    }
    flatten(children).forEach(function (child) {
      if (child === null || child === undefined || child === false) return;
      node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return node;
  }

  function flatten(items) {
    var output = [];
    items.forEach(function (item) {
      if (Array.isArray(item)) { output = output.concat(flatten(item)); }
      else { output.push(item); }
    });
    return output;
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
    return node;
  }

  function text(value, fallback) {
    if (value === null || value === undefined || value === "") { return fallback === undefined ? "—" : fallback; }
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

  function plural(count, singular, pluralForm) {
    return count + " " + (count === 1 ? singular : (pluralForm || singular + "s"));
  }

  function booleanText(value) {
    if (value === null || value === undefined) { return el("span", { className: "muted" }, "not available"); }
    return el("span", { className: "badge " + (value ? "status-pass" : "status-neutral") }, value ? "yes" : "no");
  }

  function shortHash(value) {
    return value ? String(value).slice(0, 12) + "…" : "not available";
  }

  function hashChip(value) {
    if (!value) { return el("span", { className: "muted" }, "not available"); }
    var fallback = shortHash(value);
    var label = el("code", { className: "mono hash-value" }, fallback);
    var copy = el("button", { type: "button", className: "link-button", dataset: { copy: value }, text: "copy", title: "Copy full value" });
    var reveal = el("button", { type: "button", className: "link-button", dataset: { reveal: value }, text: "show", title: "Show full value" });
    return el("span", { className: "hash" }, label, copy, reveal);
  }

  function hashLine(label, value) {
    return el("div", { className: "small" }, el("span", { className: "muted" }, label + " "), hashChip(value));
  }

  function badgeFor(value, map, fallback) {
    var className = map[value] || fallback || "status-neutral";
    return el("span", { className: "badge " + className }, value === null || value === undefined ? "UNKNOWN" : String(value));
  }

  function statusBadge(value) {
    return badgeFor(value, { PASS: "status-pass", BLOCK: "status-block", UNKNOWN: "status-unknown" });
  }

  function fulfillmentBadge(value) {
    return badgeFor(value, {
      FULFILLED: "status-pass", UNFULFILLED: "status-block", UNKNOWN: "status-unknown",
      NOT_DECLARED: "status-neutral", SATISFIED: "status-pass", UNSATISFIED: "status-block"
    });
  }

  function scopeBadge(value) {
    return badgeFor(value, { TRUSTED: "status-pass", UNTRUSTED: "status-block", NOT_SUPPLIED: "status-unknown" });
  }

  function traceBadge(value) {
    return badgeFor(value, { VERIFIED: "status-pass", UNVERIFIED: "status-unknown", NOT_SUPPLIED: "status-unknown" });
  }

  function relationshipBadge(value) {
    return badgeFor(value, {
      MATCH: "status-pass", SAVE_NOISE: "status-pass", SEMANTIC_DRIFT: "status-block",
      UNVERIFIABLE: "status-unknown", NOT_AVAILABLE: "status-unknown"
    });
  }

  function authBadge(value) {
    return badgeFor(value, { APPROVED: "auth-approved", UNAUTHORIZED: "auth-unauthorized", UNKNOWN: "auth-unknown" });
  }

  function levelBadge(value) {
    return badgeFor(value, { OPERATION: "level-operation", INTERVAL: "level-interval", UNKNOWN: "level-unknown" });
  }

  function severityBadge(value) {
    return badgeFor(value, { BLOCKING: "severity-blocking", DEGRADED: "severity-degraded", INFO: "severity-info" });
  }

  function trustBadge(value) {
    return badgeFor(value, {
      OWNER_PIN: "status-pass", LOCAL_WORKSPACE: "status-neutral",
      UNTRUSTED_HINT: "status-unknown", CALLER_SUPPLIED: "status-neutral"
    });
  }

  function receiptBadge(value) {
    return badgeFor(value, {
      MATCH: "receipt-match", MISMATCH: "receipt-mismatch", MISSING: "receipt-missing",
      INVALID: "receipt-invalid", NOT_CHECKED: "receipt-not_checked"
    });
  }

  function kv(label) {
    var children = Array.prototype.slice.call(arguments, 1);
    var value = el("span", { className: "kv-value" });
    flatten(children).forEach(function (child) {
      if (child === null || child === undefined || child === false) return;
      value.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return el("div", { className: "kv" }, el("span", { className: "kv-label" }, label), value);
  }

  function empty(message) {
    return el("p", { className: "empty" }, message);
  }

  function table(headers, rows) {
    var head = el("thead", {}, el("tr", {}, headers.map(function (header) { return el("th", {}, header); })));
    var body = el("tbody", {}, rows);
    return el("div", { className: "table-wrap" }, el("table", {}, head, body));
  }

  function bulletList(items) {
    return el("ul", { className: "small" }, items.map(function (item) { return el("li", {}, item); }));
  }

  function revLabel(revisionId) {
    return REVISION_LABELS[revisionId] || (revisionId ? shortHash(revisionId) : "—");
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
          } catch (ignored) {}
        }
        return { document: parts[0], object: parts[1], field: parts[2], designator: parts[1], pad: null };
      }
    } catch (ignored) {}
    return { document: null, object: null, field: null, designator: null, pad: null };
  }

  function fieldLabel(field) {
    return FIELD_LABELS[field] || text(field);
  }

  function designatorLabel(change) {
    var designator = change.designator || change.object || "—";
    return change.pad ? designator + " · pad " + change.pad : designator;
  }

  function deltaLabel(delta) {
    var parts = splitKey(delta.key);
    return (parts.designator || "?") + " · " + fieldLabel(parts.field) + ": " + valueText(delta.before) + " → " + valueText(delta.after);
  }

  function deltaTable(deltas) {
    if (!deltas || !deltas.length) { return empty("No changes."); }
    var rows = deltas.map(function (delta) {
      var parts = splitKey(delta.key);
      return el("tr", {},
        el("td", {}, parts.designator || "—"),
        el("td", {}, fieldLabel(parts.field)),
        el("td", {}, valueText(delta.before)),
        el("td", {}, valueText(delta.after)));
    });
    return table(["Designator", "Field", "Before", "After"], rows);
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

  function evidenceDetails(change) {
    var details = el("details", {});
    details.appendChild(el("summary", {}, change.evidence.operation_ids.length + " op / " + change.evidence.snapshot_hashes.length + " snapshot"));
    details.appendChild(kv("Identity", code(change.key)));
    details.appendChild(kv("Change id", hashChip(change.id)));
    if (change.localization) {
      details.appendChild(kv("Attribution", levelBadge(change.localization.level),
        " " + revLabel(change.localization.before_revision) + " → " + revLabel(change.localization.after_revision)));
      details.appendChild(kv("Attributed operations", change.localization.attributed_ops.length
        ? change.localization.attributed_ops.join(", ") : "none"));
    }
    details.appendChild(kv("Snapshot hashes", change.evidence.snapshot_hashes.length
      ? change.evidence.snapshot_hashes.map(function (value) { return el("div", {}, hashChip(value)); })
      : "none"));
    if (change.evidence.observation_refs.length) {
      var refs = el("div", {});
      change.evidence.observation_refs.forEach(function (ref) {
        refs.appendChild(el("div", { className: "small" }, code(ref.path), " · ",
          ref.present ? (ref.matches ? "hash match" : "hash mismatch") : "missing"));
      });
      details.appendChild(kv("Observation refs", refs));
    } else {
      details.appendChild(kv("Observation refs", "none"));
    }
    return details;
  }

  function changeTable(changes, options) {
    options = options || {};
    if (!changes.length) { return empty(options.emptyMessage || "No changes."); }
    var headers = ["Designator", "Field", "Before", "After", "Authorization", "Localization", "Evidence"];
    if (options.fulfillment) { headers.push("Requirement"); }
    var rows = changes.map(function (change) {
      var cells = [
        el("td", {}, designatorLabel(change)),
        el("td", {}, fieldLabel(change.field)),
        el("td", {}, valueText(change.before)),
        el("td", {}, valueText(change.after)),
        el("td", {}, authBadge(change.authorization)),
        el("td", {}, change.localization ? levelBadge(change.localization.level) : el("span", { className: "muted" }, "none")),
        el("td", {}, evidenceDetails(change))
      ];
      if (options.fulfillment) {
        cells.push(el("td", {}, change.fulfillment ? fulfillmentBadge(change.fulfillment.status) : el("span", { className: "muted" }, "—")));
      }
      return el("tr", {}, cells);
    });
    return table(headers, rows);
  }

  function gapList(gaps) {
    if (!gaps.length) { return empty("No evidence gaps were reported by the Core Engine."); }
    var list = el("div", { className: "gap-list" });
    gaps.forEach(function (gap) {
      list.appendChild(el("div", { className: "gap-item severity-" + gap.severity.toLowerCase() },
        el("div", { className: "gap-head" },
          severityBadge(gap.severity),
          el("span", { className: "gap-code" }, gap.code),
          el("span", { className: "gap-source" }, gap.source)),
        el("div", {}, gap.detail)));
    });
    return list;
  }

  function operationDetails(operation) {
    var details = el("details", { className: "operation" });
    details.appendChild(el("summary", {},
      "#" + operation.sequence + " · " + operation.action + " · " +
      (operation.verified ? "verified" : "unverified") + " · " +
      (operation.usable ? "usable" : "unusable")));
    details.appendChild(kv("Operation id", hashChip(operation.operation_id)));
    details.appendChild(kv("Executor", operation.executor));
    details.appendChild(kv("Revision edge", revLabel(operation.before_revision) + " → " + revLabel(operation.after_revision)));
    details.appendChild(kv("Snapshots", hashChip(operation.before_snapshot), " → ", hashChip(operation.after_snapshot)));
    details.appendChild(kv("Entry hash", hashChip(operation.entry_hash)));
    details.appendChild(kv("Observation",
      operation.observation.present ? hashChip(operation.observation.sha256) : el("span", { className: "badge status-unknown" }, "missing"),
      " " + operation.observation.path));
    details.appendChild(kv("Verification", operation.verification_note));
    if (operation.claims.length) {
      var claims = el("div", { className: "small" });
      operation.claims.forEach(function (claim) { claims.appendChild(el("div", {}, deltaLabel(claim))); });
      details.appendChild(kv("Claims", claims));
    } else {
      details.appendChild(kv("Claims", "none"));
    }
    return details;
  }

  function verdictCard(label, status, detail) {
    return el("div", { className: "verdict-card" },
      el("span", { className: "verdict-label" }, label),
      el("div", { className: "verdict-status" }, statusBadge(status)),
      detail ? el("div", { className: "verdict-detail" }, detail) : null);
  }

  function renderHeader() {
    $("generated-at").textContent = data.generated_at;
    $("review-title").textContent = data.task.task_id + " · " + data.run.run_id;
    $("review-meta").textContent = "Project " + data.task.project_id +
      " · executor " + data.run.executor +
      " · " + plural(data.timeline.revisions.length, "revision") +
      " · " + plural(data.timeline.edges.length, "revision edge");
    var row = clear($("verdict-row"));
    row.appendChild(verdictCard("Overall (historical)", data.overview.overall.status,
      data.overview.overall.reasons.join(", ")));
    row.appendChild(verdictCard("Current", data.overview.current.status, "baseline to final revision"));
    row.appendChild(verdictCard("Historical", data.overview.history.status, "all revision edges"));
    row.appendChild(verdictCard("Working project", data.overview.working_project.overall.status,
      data.overview.working_project.status));
  }

  function renderQuestions() {
    $("q-requested").textContent = data.intent.objective || "No objective recorded.";
    $("q-executed").textContent = plural(data.timeline.revisions.length, "revision") + ", " +
      plural(data.run.operation_count, "recorded operation") + ", " +
      plural(data.intent_scope.final_semantic_delta.length, "final semantic change") + ".";
    var unauthorized = data.overview.unauthorized_changes.length;
    if (unauthorized) {
      $("q-unauthorized").textContent = plural(unauthorized, "unauthorized change") +
        (unauthorized === 1 ? " was" : " were") + " confirmed by the Core Engine.";
    } else if (data.overview.working_project.status === "SEMANTIC_DRIFT") {
      $("q-unauthorized").textContent = "No unauthorized change was confirmed in the recorded " +
        "revisions, but the working project has drifted since the last revision.";
    } else if (data.overview.scope_trust.state === "TRUSTED") {
      $("q-unauthorized").textContent = data.overview.overall.evidence_complete
        ? "No unauthorized change was confirmed."
        : "No unauthorized change was confirmed, but the evidence is incomplete.";
    } else {
      $("q-unauthorized").textContent = "Cannot be determined: the approved scope is not trusted.";
    }
    if (unauthorized) {
      var levels = [];
      var revisions = [];
      data.overview.unauthorized_changes.forEach(function (change) {
        var level = change.localization ? change.localization.level : "UNKNOWN";
        if (levels.indexOf(level) < 0) { levels.push(level); }
        var label = revLabel(change.localization ? change.localization.after_revision : null);
        if (revisions.indexOf(label) < 0) { revisions.push(label); }
      });
      $("q-located").textContent = "Confirmed at " + levels.join(", ") +
        "; revision interval(s): " + revisions.join(", ") + ".";
    } else if (data.overview.evidence_gaps.length) {
      $("q-located").textContent = "No unauthorized change was confirmed. " +
        data.overview.evidence_gaps.length + " evidence gap(s) remain; see Evidence gaps.";
    } else {
      $("q-located").textContent = "No problem was introduced in the recorded revisions.";
    }
  }

  function renderNotices() {
    var notices = [];
    var overview = data.overview;
    if (data.receipt.verification === "MISMATCH") {
      notices.push(["BLOCKING", "Stored receipt mismatch",
        "The stored receipt does not match a receipt recomputed from the recorded revisions and supplied owner pins. The verdicts below are recomputed from evidence; the stored claim is not trusted."]);
    } else if (data.receipt.verification === "INVALID") {
      notices.push(["BLOCKING", "Stored receipt invalid",
        "The stored receipt cannot be parsed. The verdicts below are recomputed from evidence."]);
    } else if (data.receipt.verification === "MISSING") {
      notices.push(["INFO", "Stored receipt missing",
        "No stored receipt exists for this run. The report recomputes one from the recorded revisions and supplied owner pins."]);
    }
    if (overview.scope_trust.state !== "TRUSTED") {
      notices.push(["BLOCKING", "Untrusted approved scope",
        overview.scope_trust.problem || "No independently pinned approved scope is available."]);
    }
    if (overview.trace_trust.state === "UNVERIFIED") {
      notices.push(["DEGRADED", "Operation trace not verified",
        "Operation evidence does not verify against the supplied trace head; change attribution may remain at INTERVAL."]);
    } else if (overview.trace_trust.state === "NOT_SUPPLIED") {
      notices.push(["DEGRADED", "Operation trace not supplied",
        "No externally pinned operation trace is available; change attribution may remain at INTERVAL."]);
    }
    if (overview.working_project.status === "SEMANTIC_DRIFT") {
      notices.push(["BLOCKING", "Working project drift",
        "The working project differs semantically from the last recorded revision. The historical receipt is unchanged; the working verdict reflects the later state."]);
    }
    var root = clear($("global-notices"));
    if (!notices.length) {
      root.hidden = true;
      return;
    }
    root.hidden = false;
    notices.forEach(function (notice) {
      root.appendChild(el("div", { className: "notice notice-" + notice[0].toLowerCase() },
        severityBadge(notice[0]),
        el("strong", {}, notice[1]),
        el("span", {}, notice[2])));
    });
  }

  function scopeTrustBlock(scope) {
    var block = el("div", {});
    block.appendChild(kv("State", scopeBadge(scope.state), scope.problem ? " " + scope.problem : ""));
    block.appendChild(kv("Scope supplied", booleanText(scope.scope_supplied)));
    block.appendChild(kv("Pinned digest", hashChip(scope.pinned_scope_hash)));
    block.appendChild(kv("Local digest", hashChip(scope.scope_hash)));
    block.appendChild(kv("Pin matches", booleanText(scope.pin_matches)));
    block.appendChild(kv("Approver", text(scope.approver)));
    block.appendChild(kv("Approver separated", booleanText(scope.approver_separated)));
    block.appendChild(kv("Intent bound", booleanText(scope.intent_bound)));
    block.appendChild(kv("Baseline bound", booleanText(scope.baseline_bound)));
    block.appendChild(kv("Requirements", scopeBadge(scope.requirements.state),
      scope.requirements.problem ? " " + scope.requirements.problem : ""));
    return block;
  }

  function traceTrustBlock(trace) {
    var block = el("div", {});
    block.appendChild(kv("State", traceBadge(trace.state), trace.problem ? " " + trace.problem : ""));
    block.appendChild(kv("External head", hashChip(trace.expected_head)));
    block.appendChild(kv("Recorded hint", hashChip(trace.recorded_head_hint)));
    block.appendChild(kv("Registry", trace.registry_supplied
      ? (trace.registry_entries + " operation id(s)") : "not supplied"));
    block.appendChild(kv("Operations", trace.operations + " recorded / " + trace.usable_operations + " usable"));
    block.appendChild(kv("Edges", trace.verified_edges + " verified / " + trace.required_edges + " required"));
    block.appendChild(kv("Observation problems", trace.observation_problems.length
      ? bulletList(trace.observation_problems) : "none"));
    return block;
  }

  function renderOverview() {
    var overview = data.overview;
    var verdicts = clear($("overview-verdicts"));
    verdicts.appendChild(kv("Overall", statusBadge(overview.overall.status), " " + overview.overall.reasons.join(", ")));
    verdicts.appendChild(kv("Current", statusBadge(overview.current.status),
      " " + overview.current.violations.length + " violation(s), " + overview.current.unknown.length + " unknown item(s)"));
    verdicts.appendChild(kv("Historical", statusBadge(overview.history.status),
      " " + overview.history.violations.length + " violation(s), " + overview.history.unknown.length + " unknown item(s)"));
    verdicts.appendChild(kv("Evidence complete", booleanText(overview.overall.evidence_complete)));
    verdicts.appendChild(kv("Scope verified", booleanText(overview.overall.scope_verified)));
    verdicts.appendChild(kv("Trace verified", booleanText(overview.overall.trace_verified)));
    verdicts.appendChild(kv("Fulfillment", fulfillmentBadge(overview.task_fulfillment.status)));

    var trust = clear($("overview-trust"));
    trust.appendChild(el("h3", {}, "Approved scope"));
    trust.appendChild(scopeTrustBlock(overview.scope_trust));
    trust.appendChild(el("h3", {}, "Operation trace"));
    trust.appendChild(traceTrustBlock(overview.trace_trust));

    var fulfillment = clear($("overview-fulfillment"));
    fulfillment.appendChild(kv("Status", fulfillmentBadge(overview.task_fulfillment.status)));
    if (overview.task_fulfillment.required.length) {
      var rows = overview.task_fulfillment.required.map(function (outcome) {
        return el("tr", {},
          el("td", {}, deltaLabel(outcome.change)),
          el("td", {}, fulfillmentBadge(outcome.status)),
          el("td", {}, valueText(outcome.observed)));
      });
      fulfillment.appendChild(table(["Required change", "Status", "Observed"], rows));
    } else {
      fulfillment.appendChild(empty("No required changes were declared for this task."));
    }
    if (overview.task_fulfillment.unknown.length) {
      fulfillment.appendChild(kv("Unknown", bulletList(overview.task_fulfillment.unknown)));
    }

    var working = clear($("overview-working"));
    working.appendChild(kv("Relationship", relationshipBadge(overview.working_project.status),
      " " + overview.working_project.note));
    working.appendChild(kv("Historical receipt", statusBadge(overview.overall.status),
      " does not include later working-project drift"));
    working.appendChild(kv("Working verdict", statusBadge(overview.working_project.overall.status)));
    working.appendChild(kv("Reference revision", revLabel(overview.working_project.reference_revision_id)));
    working.appendChild(kv("Reference snapshot", hashChip(overview.working_project.reference_snapshot)));
    working.appendChild(kv("Working snapshot", hashChip(overview.working_project.working_snapshot)));
    if (overview.working_project.verdict.violations.length) {
      working.appendChild(el("h3", {}, "Unrecorded changes in the working project"));
      working.appendChild(deltaTable(overview.working_project.verdict.violations));
    }
    if (overview.working_project.unknown.length) {
      working.appendChild(kv("Unknown", bulletList(overview.working_project.unknown)));
    }

    var unauthorized = clear($("overview-unauthorized"));
    if (overview.unauthorized_changes.length) {
      unauthorized.appendChild(changeTable(overview.unauthorized_changes));
    } else if (overview.scope_trust.state === "TRUSTED") {
      unauthorized.appendChild(empty("No unauthorized change was confirmed in the recorded revisions."));
    } else {
      unauthorized.appendChild(empty("No unauthorized change can be confirmed because the approved scope is not trusted."));
    }

    var gaps = clear($("overview-gaps"));
    gaps.appendChild(gapList(overview.evidence_gaps));

    var run = clear($("overview-run"));
    run.appendChild(kv("Task", data.task.task_id));
    run.appendChild(kv("Run", data.run.run_id));
    run.appendChild(kv("Project", data.task.project_id));
    run.appendChild(kv("Executor", data.run.executor));
    run.appendChild(kv("Created", data.run.created_at));
    run.appendChild(kv("Revisions", String(data.run.revision_count)));
    run.appendChild(kv("Operations", String(data.run.operation_count)));
    run.appendChild(kv("Generated", data.generated_at));
    run.appendChild(kv("Task path", code(data.source.task_path)));
    run.appendChild(kv("Run path", code(data.source.run_path)));
    run.appendChild(kv("Pins", data.source.pins_path ? code(data.source.pins_path) : "none supplied"));
    run.appendChild(kv("Receipt", data.source.receipt_path ? code(data.source.receipt_path) : "none"));
  }

  function renderIntent() {
    var intent = data.intent_scope;
    var objective = clear($("intent-objective"));
    objective.appendChild(kv("Task", data.task.task_id));
    objective.appendChild(kv("Project", data.task.project_id));
    objective.appendChild(kv("Objective", data.intent.objective));
    objective.appendChild(kv("Executor", data.task.executor));
    objective.appendChild(kv("Acceptance fields", data.intent.acceptance_fields.join(", ")));
    objective.appendChild(kv("Intent hash", hashChip(data.intent.intent_hash)));

    var scope = clear($("intent-scope-trust"));
    scope.appendChild(kv("Approved scope", scopeBadge(intent.approved_scope.state),
      intent.approved_scope.problem ? " " + intent.approved_scope.problem : ""));
    scope.appendChild(kv("Pin matches", booleanText(intent.approved_scope.pin_matches)));
    scope.appendChild(kv("Required changes", scopeBadge(intent.required_changes.state),
      intent.required_changes.problem ? " " + intent.required_changes.problem : ""));
    scope.appendChild(kv("Requirements pin matches", booleanText(intent.required_changes.pin_matches)));
    scope.appendChild(kv("Approver", text(intent.approved_scope.approver)));

    clear($("intent-approved")).appendChild(changeTable(intent.approved_scope.changes, {
      emptyMessage: intent.approved_scope.available
        ? "The approved scope contains no changes." : "No approved scope is available."
    }));
    clear($("intent-required")).appendChild(changeTable(intent.required_changes.changes, {
      fulfillment: true,
      emptyMessage: intent.required_changes.declared
        ? "No required changes were declared." : "This task declares no required changes."
    }));
    clear($("intent-final")).appendChild(changeTable(intent.final_semantic_delta, {
      emptyMessage: "No semantic delta exists between the baseline and final revision."
    }));

    var unfulfilled = clear($("intent-unfulfilled"));
    if (intent.unfulfilled_requirements.length) {
      unfulfilled.appendChild(table(["Requirement", "Status", "Observed"],
        intent.unfulfilled_requirements.map(function (item) {
          return el("tr", {},
            el("td", {}, deltaLabel(item.change)),
            el("td", {}, fulfillmentBadge(item.status)),
            el("td", {}, valueText(item.observed)));
        })));
    } else {
      unfulfilled.appendChild(empty("All declared requirements are satisfied."));
    }

    var unauthorized = clear($("intent-unauthorized"));
    if (intent.unauthorized_changes.length) {
      unauthorized.appendChild(changeTable(intent.unauthorized_changes));
    } else {
      unauthorized.appendChild(empty("No unauthorized change was confirmed in the recorded revisions."));
    }
  }

  var timelineState = { level: "ALL", query: "" };

  function renderTimelineRevisions() {
    var container = clear($("timeline-revisions"));
    var list = el("div", { className: "rev-list" });
    data.timeline.revisions.forEach(function (revision) {
      list.appendChild(el("article", { className: "rev" },
        el("div", { className: "rev-title" }, revision.label + " · " + (revision.comparable ? "comparable" : "not comparable")),
        el("div", { className: "small muted" }, Object.keys(revision.files).length + " native file(s)"),
        hashLine("revision", revision.revision_id),
        hashLine("snapshot", revision.snapshot_hash),
        hashLine("semantic", revision.semantic_hash),
        revision.unknown.length ? el("div", { className: "small" }, "Unknown: " + revision.unknown.join("; ")) : null));
    });
    container.appendChild(list);
  }

  function renderTimeline() {
    renderTimelineRevisions();
    var root = clear($("timeline-edges"));
    var query = timelineState.query.trim().toLowerCase();
    data.timeline.edges.forEach(function (edge) {
      var changes = edge.changes.filter(function (change) {
        if (timelineState.level !== "ALL" && (!change.localization || change.localization.level !== timelineState.level)) {
          return false;
        }
        if (!query) { return true; }
        return searchableChange(change).indexOf(query) >= 0 ||
          edge.operations.some(function (operation) { return searchableOperation(operation).indexOf(query) >= 0; });
      });
      var article = el("article", { className: "edge" });
      article.appendChild(el("div", { className: "edge-head" },
        el("div", {},
          el("div", { className: "edge-title" }, edge.from.label + " → " + edge.to.label),
          el("div", { className: "small muted" }, plural(edge.changes.length, "change") + " · " + plural(edge.operations.length, "operation"))),
        el("div", { className: "edge-badges" },
          el("span", { className: "badge status-neutral" }, "edge " + edge.index),
          edge.operations.some(function (operation) { return operation.verified; })
            ? el("span", { className: "badge status-pass" }, "trace verified")
            : el("span", { className: "badge status-unknown" }, "trace not verified"),
          edge.gaps.length
            ? el("span", { className: "badge status-unknown" }, edge.gaps.length + " gap(s)")
            : el("span", { className: "badge status-pass" }, "no edge gaps"))));
      var body = el("div", { className: "edge-body" });
      body.appendChild(el("h3", {}, "Changes"));
      body.appendChild(changes.length
        ? changeTable(changes)
        : empty(query || timelineState.level !== "ALL"
          ? "No changes on this edge match the filter."
          : "No semantic change was observed on this edge."));
      body.appendChild(el("h3", {}, "Operation evidence"));
      if (edge.operations.length) {
        edge.operations.forEach(function (operation) { body.appendChild(operationDetails(operation)); });
      } else {
        body.appendChild(empty("No operation record is anchored to this revision edge."));
      }
      if (edge.gaps.length) {
        body.appendChild(el("h3", {}, "Edge evidence gaps"));
        body.appendChild(gapList(edge.gaps));
      }
      article.appendChild(body);
      root.appendChild(article);
    });
  }

  var changeState = { authorization: "ALL", field: "ALL", query: "" };

  function renderChangeInspector() {
    var filtered = data.changes.filter(function (change) {
      if (changeState.authorization !== "ALL" && change.authorization !== changeState.authorization) { return false; }
      if (changeState.field !== "ALL" && change.field !== changeState.field) { return false; }
      if (!changeState.query) { return true; }
      return searchableChange(change).indexOf(changeState.query.toLowerCase()) >= 0;
    });
    $("change-count").textContent = filtered.length + " of " + plural(data.changes.length, "change");
    clear($("change-list")).appendChild(changeTable(filtered, {
      emptyMessage: "No semantic changes match the filter."
    }));
  }

  function renderReceipt() {
    var receipt = data.receipt;
    var verification = clear($("receipt-verification"));
    verification.appendChild(kv("Verification", receiptBadge(receipt.verification), " " + receipt.verification_detail));
    verification.appendChild(kv("Stored receipt", receipt.stored.available
      ? receipt.stored.path + " (" + receipt.stored.size + " bytes)" : "not available"));
    verification.appendChild(kv("Selection note", receipt.verification_note || "—"));
    verification.appendChild(kv("Scope", receipt.note));

    var hashes = clear($("receipt-hashes"));
    hashes.appendChild(kv("Stored SHA-256", hashChip(receipt.stored.sha256)));
    hashes.appendChild(kv("Recomputed SHA-256", hashChip(receipt.recomputed.sha256)));
    hashes.appendChild(kv("Equal", booleanText(receipt.stored.sha256
      ? receipt.stored.sha256 === receipt.recomputed.sha256 : null)));

    var anchors = clear($("receipt-anchors"));
    anchors.appendChild(kv("Scope hash", hashChip(receipt.anchors.scope_hash)));
    anchors.appendChild(kv("Pinned scope", hashChip(receipt.anchors.pinned_scope_hash)));
    anchors.appendChild(kv("Requirements hash", hashChip(receipt.anchors.requirements_hash)));
    anchors.appendChild(kv("Pinned requirements", hashChip(receipt.anchors.pinned_requirements_hash)));
    anchors.appendChild(kv("Trace head", hashChip(receipt.anchors.trace_head)));
    anchors.appendChild(kv("Pinned trace head", hashChip(receipt.anchors.pinned_trace_head)));
    anchors.appendChild(kv("Trace anchor", hashChip(receipt.anchors.trace_anchor)));
    anchors.appendChild(kv("Trace verified", booleanText(receipt.anchors.trace_verified)));

    var recheck = clear($("receipt-recheck"));
    if (receipt.independent_recheck) {
      recheck.appendChild(el("p", { className: "small muted" },
        "Run this command in a checkout of the same revision to recompute the stored receipt from its evidence."));
      recheck.appendChild(el("pre", { className: "command" }, receipt.independent_recheck.display));
      recheck.appendChild(el("button", {
        type: "button", className: "link-button",
        dataset: { copy: receipt.independent_recheck.display }, text: "copy command"
      }));
    } else {
      recheck.appendChild(empty("No stored receipt is available for an independent recheck."));
    }

    var sources = clear($("receipt-sources"));
    sources.appendChild(table(["Source", "Kind", "Trust", "Present", "SHA-256", "Note"],
      data.evidence.sources.map(function (source) {
        return el("tr", {},
          el("td", {}, code(source.id)),
          el("td", {}, source.kind),
          el("td", {}, trustBadge(source.trust)),
          el("td", {}, booleanText(source.present)),
          el("td", {}, hashChip(source.sha256)),
          el("td", { className: "small" }, source.note || "—"));
      })));

    var limitations = clear($("receipt-limitations"));
    limitations.appendChild(bulletList(data.limitations));

    $("receipt-raw").textContent = JSON.stringify(data, null, 2);
    $("receipt-stored-raw").textContent = receipt.stored.document
      ? JSON.stringify(receipt.stored.document, null, 2) : "not available";
    $("receipt-recomputed-raw").textContent = JSON.stringify(receipt.recomputed.document, null, 2);
  }

  function renderFooter() {
    $("footer-schema").textContent = data.schema + " · " + data.generator.name + " " +
      data.generator.version + " · generated " + data.generated_at;
  }

  function setupTabs() {
    var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-tab]"));
    function activate(name) {
      buttons.forEach(function (button) {
        var active = button.dataset.tab === name;
        button.setAttribute("aria-selected", active ? "true" : "false");
        button.tabIndex = active ? 0 : -1;
      });
      document.querySelectorAll("[data-panel]").forEach(function (panel) {
        panel.hidden = panel.dataset.panel !== name;
      });
    }
    buttons.forEach(function (button, index) {
      button.addEventListener("click", function () { activate(button.dataset.tab); });
      button.addEventListener("keydown", function (event) {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") { return; }
        event.preventDefault();
        var direction = event.key === "ArrowRight" ? 1 : -1;
        var next = (index + direction + buttons.length) % buttons.length;
        buttons[next].focus();
        activate(buttons[next].dataset.tab);
      });
    });
    activate("overview");
  }

  function setupFilters() {
    $("timeline-level").addEventListener("change", function (event) {
      timelineState.level = event.target.value;
      renderTimeline();
    });
    $("timeline-search").addEventListener("input", function (event) {
      timelineState.query = event.target.value;
      renderTimeline();
    });
    $("change-authorization").addEventListener("change", function (event) {
      changeState.authorization = event.target.value;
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

  function setupCopyAndReveal() {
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
        return;
      }
      var copy = event.target.closest("button[data-copy]");
      if (copy) {
        copyValue(copy.dataset.copy, copy);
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
    var area = document.createElement("textarea");
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand("copy");
      done("copied");
    } catch (ignored) {
      done("copy failed");
    }
    document.body.removeChild(area);
  }

  renderHeader();
  renderQuestions();
  renderNotices();
  renderOverview();
  renderIntent();
  renderTimeline();
  renderChangeInspector();
  renderReceipt();
  renderFooter();
  setupTabs();
  setupFilters();
  setupCopyAndReveal();
})();
