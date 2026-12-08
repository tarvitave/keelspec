/* keelspec.com playground. Talks to /api/play/* (the site API forwards it to the
   playground container). Everything the server sends is inserted as text, never
   as HTML: specs are written by visitors. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { files: [], current: null, dirty: false, config: null, run: null,
                poll: null, workflow: null };

  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "class") n.className = attrs[k];
      else if (k === "text") n.textContent = attrs[k];
      else if (k.slice(0, 2) === "on") n.addEventListener(k.slice(2), attrs[k]);
      else n.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (c) {
      if (c == null) return;
      n.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return n;
  }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); return n; }

  function api(method, path, body) {
    var opts = { method: method, headers: { "Accept": "application/json" },
                 credentials: "same-origin" };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    return fetch("/api/play/" + path, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) {
          var err = new Error(typeof data.detail === "string" ? data.detail
                              : "the playground answered " + r.status);
          err.status = r.status;
          throw err;
        }
        return data;
      });
    });
  }

  function note(target, text, kind) {
    clear(target).appendChild(el("p", { class: "pg-note " + (kind || ""), text: text }));
  }

  /* ── the workflow diagram ─────────────────────────────────────────────── */
  var KIND_LABEL = { agent: "agent", decision: "decision", rule: "rule", tool: "tool",
                     human: "human", handoff: "handoff", end: "end" };

  function routes(step) {
    var out = [];
    if (step.next) out.push(["next", step.next]);
    if (step.choices) Object.keys(step.choices).forEach(function (k) {
      out.push([k, step.choices[k]]); });
    if (step.routes) Object.keys(step.routes).forEach(function (k) {
      out.push([k, step.routes[k]]); });
    ["then", "else", "approved", "rejected"].forEach(function (k) {
      if (typeof step[k] === "string") out.push([k, step[k]]);
    });
    if (step.timeout && typeof step.timeout === "object" && step.timeout.next)
      out.push(["timeout", step.timeout.next]);
    return out;
  }

  function detail(step) {
    if (step.kind === "agent") return step.agent || "";
    if (step.kind === "tool") return (step.tool || "") + (step.operation ? "." + step.operation : "");
    if (step.kind === "rule") {
      var r = step.rule || {};
      return typeof r === "object" ? [r.arg, r.op, r.value].join(" ") : String(r);
    }
    if (step.kind === "human") {
      var t = step.timeout || {};
      var span = Object.keys(t).filter(function (k) { return k !== "next"; })
        .map(function (k) { return t[k] + " " + k; }).join(" ");
      return "approvers: " + [].concat(step.approvers || []).join(", ") +
        (span ? " · times out after " + span : "");
    }
    if (step.kind === "handoff") return "to " + (step.to || step.queue || "a person");
    if (step.kind === "decision") return "the model picks one route";
    return "";
  }

  function drawWorkflow() {
    var box = clear($("pg-flow"));
    var wf = state.workflow;
    if (!wf) { note(box, "The workflow did not build. Validate to see why.", "bad"); return; }
    var walked = {}, current = null;
    if (state.run) {
      (state.run.path || []).forEach(function (p) { walked[p.split(":")[0]] = true; });
      var last = (state.run.steps || []).slice(-1)[0];
      if (state.run.running && last) current = last.step;
      (state.run.pending || []).forEach(function (p) {
        (state.run.steps || []).forEach(function (s) {
          if (s.outcome === "awaiting_approval") current = s.step; });
      });
    }
    (wf.steps || []).forEach(function (step) {
      var cls = "pg-step k-" + (step.kind || "x");
      if (walked[step.id]) cls += " walked";
      if (current === step.id) cls += " current";
      if (step._money) cls += " money";
      var r = routes(step).map(function (pair) {
        return el("span", { class: "pg-route" }, [
          el("span", { class: "pg-route-label", text: pair[0] }), " → " + pair[1]]);
      });
      box.appendChild(el("div", { class: cls }, [
        el("span", { class: "pg-kind", text: KIND_LABEL[step.kind] || step.kind || "?" }),
        el("div", { class: "pg-step-main" }, [
          el("strong", { text: step.id || "?" }),
          el("span", { class: "pg-detail", text: detail(step) }),
          step._money ? el("span", { class: "pg-money", text: "moves money: " + step._money }) : null,
          el("div", { class: "pg-routes" }, r)])]));
    });
  }

  function loadWorkflow() {
    return api("GET", "workflow").then(function (d) {
      state.workflow = d.workflow; drawWorkflow();
    }).catch(function (e) { note($("pg-flow"), e.message, "bad"); });
  }

  /* ── files and the editor ─────────────────────────────────────────────── */
  function drawFiles() {
    var list = clear($("pg-files"));
    var groups = {};
    state.files.forEach(function (f) {
      var folder = f.path.split("/")[1];
      (groups[folder] = groups[folder] || []).push(f);
    });
    Object.keys(groups).sort().forEach(function (g) {
      list.appendChild(el("li", { class: "pg-group", text: g }));
      groups[g].forEach(function (f) {
        var name = f.path.split("/").pop();
        list.appendChild(el("li", {}, [el("button", {
          type: "button",
          class: "pg-file" + (state.current === f.path ? " on" : "") + (f.editable ? "" : " ro"),
          title: f.editable ? f.path : f.path + " (read-only here)",
          onclick: function () { openFile(f.path); }
        }, [name, f.editable ? null : el("span", { class: "pg-lock", text: " read-only" })])]));
      });
    });
  }

  function openFile(path) {
    if (state.dirty && !window.confirm("Discard your unsaved edit?")) return;
    var f = state.files.filter(function (x) { return x.path === path; })[0];
    if (!f) return;
    state.current = path; state.dirty = false;
    $("pg-path").textContent = path;
    $("pg-editor").value = f.text;
    $("pg-editor").readOnly = !f.editable;
    $("pg-save").disabled = !f.editable;
    $("pg-delete").disabled = !f.editable;
    note($("pg-edit-msg"), f.editable ? "Edit, then Save. Saving never runs anything."
      : "TOOL- files and other read-only files name the programs the server runs, so they "
        + "cannot be edited here.", f.editable ? "" : "warn");
    drawFiles();
  }

  function loadFiles(keep) {
    return api("GET", "files").then(function (d) {
      state.files = d.files;
      var want = keep && state.current ? state.current
        : "product/policies/POL-repair-needs-approval.md";
      state.dirty = false;
      if (!state.files.some(function (f) { return f.path === want; }))
        want = state.files[0] && state.files[0].path;
      if (want) openFile(want);
    });
  }

  function save() {
    var path = state.current, text = $("pg-editor").value;
    return api("PUT", "files", { path: path, text: text }).then(function () {
      state.dirty = false;
      state.files.forEach(function (f) { if (f.path === path) f.text = text; });
      note($("pg-edit-msg"), "Saved. Validate or Simulate to see what it changed.", "ok");
      loadWorkflow();
    }).catch(function (e) { note($("pg-edit-msg"), e.message, "bad"); });
  }

  function newFile() {
    var path = window.prompt(
      "New file path, for example product/policies/POL-my-rule.md\n" +
      "(policies POL-, agents AGENT-, workflows WF-, scenarios SCN-)", "product/policies/POL-");
    if (!path) return;
    var id = path.split("/").pop().replace(/\.md$/, "");
    var text = "---\nid: " + id + "\ntitle: \n---\n";
    api("PUT", "files", { path: path, text: text }).then(function () {
      return loadFiles(false).then(function () { openFile(path); });
    }).catch(function (e) { note($("pg-edit-msg"), e.message, "bad"); });
  }

  function del() {
    if (!state.current || !window.confirm("Delete " + state.current + " from your copy?")) return;
    api("DELETE", "files?path=" + encodeURIComponent(state.current)).then(function () {
      state.current = null; return loadFiles(false);
    }).catch(function (e) { note($("pg-edit-msg"), e.message, "bad"); });
  }

  function reset() {
    if (!window.confirm("Throw away your edits and start again from the example?")) return;
    api("POST", "reset").then(function () {
      state.current = null; state.run = null;
      loadFiles(false); loadWorkflow(); clear($("pg-results")); clear($("pg-run"));
    }).catch(function (e) { note($("pg-results"), e.message, "bad"); });
  }

  /* ── validate and simulate ────────────────────────────────────────────── */
  function busy(btn, on) { btn.disabled = on; btn.classList.toggle("busy", on); }

  function validate() {
    var out = $("pg-results"), btn = $("pg-validate");
    busy(btn, true); note(out, "Validating…");
    api("POST", "validate").then(function (r) {
      clear(out);
      out.appendChild(el("p", { class: "pg-note " + (r.result === "pass" ? "ok" : "bad"),
        text: r.result === "pass" ? "Valid: " + r.warnings + " warning(s)."
          : "Not valid: " + r.errors + " error(s), " + r.warnings + " warning(s). Nothing can run until it is." }));
      if ((r.findings || []).length) {
        out.appendChild(el("ul", { class: "pg-findings" }, r.findings.map(function (f) {
          return el("li", { class: f.severity }, [el("code", { text: f.code || "error" }), " ",
            f.message, f.where ? el("span", { class: "pg-where", text: "  " + f.where }) : null]);
        })));
      }
    }).catch(function (e) { note(out, e.message, "bad"); })
      .then(function () { busy(btn, false); });
  }

  function simulate() {
    var out = $("pg-results"), btn = $("pg-simulate");
    busy(btn, true); note(out, "Simulating every scenario with the scripted model…");
    api("POST", "simulate").then(function (r) {
      clear(out);
      if (r.refused) { note(out, r.refused, "bad"); return; }
      var passed = r.results.filter(function (x) { return x.passed; }).length;
      out.appendChild(el("p", { class: "pg-note " + (passed === r.results.length ? "ok" : "bad"),
        text: passed + " of " + r.results.length + " scenarios passed (model: " + r.model + ", offline, no cost)." }));
      out.appendChild(el("ul", { class: "pg-findings" }, r.results.map(function (x) {
        return el("li", { class: x.passed ? "pass" : "error" }, [
          el("code", { text: x.passed ? "PASS" : "FAIL" }), " ", x.scenario,
          el("span", { class: "pg-where", text: "  " + x.target + ", " + x.outcome }),
          (x.notes || []).length ? el("div", { class: "pg-sub", text: x.notes.join("; ") }) : null,
          (x.failures || []).length ? el("div", { class: "pg-sub bad", text: x.failures.join("; ") }) : null]);
      })));
    }).catch(function (e) { note(out, e.message, "bad"); })
      .then(function () { busy(btn, false); });
  }

  /* ── live runs ────────────────────────────────────────────────────────── */
  function runLimits() {
    var c = state.config, box = clear($("pg-run-limits"));
    if (!c) return;
    if (!c.run_enabled) {
      box.appendChild(el("p", { class: "pg-note warn",
        text: "Live runs are not switched on yet. Validate and Simulate work now." }));
      $("pg-run-btn").disabled = true; return;
    }
    box.appendChild(el("p", { class: "pg-note", text: c.unlocked
      ? c.runs_left + " of " + c.runs_per_day + " live runs left today."
      : "Live runs use a real model, so we ask for your email first. " +
        c.runs_per_day + " runs a day." }));
  }

  function showGate() {
    $("pg-gate").hidden = false;
    $("pg-gate-email").focus();
  }

  function unlock(ev) {
    ev.preventDefault();
    var msg = $("pg-gate-msg");
    fetch("/api/play/unlock", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: $("pg-gate-email").value,
                             company: $("pg-gate-company").value })
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) throw new Error(d.detail || "that did not work");
      });
    }).then(function () {
      $("pg-gate").hidden = true;
      return loadConfig().then(startRun);
    }).catch(function (e) { note(msg, e.message, "bad"); });
  }

  function startRun() {
    var c = state.config;
    if (c && c.run_enabled && !c.unlocked) { showGate(); return; }
    var btn = $("pg-run-btn");
    busy(btn, true);
    api("POST", "run", { case_id: $("pg-case").value }).then(function (d) {
      state.config.runs_left = d.runs_left; runLimits();
      watch(d.run_id);
    }).catch(function (e) {
      if (e.message === "email_required") { showGate(); return; }
      note($("pg-run"), e.message, "bad");
    }).then(function () { busy(btn, false); });
  }

  function watch(runId) {
    if (state.poll) clearTimeout(state.poll);
    var tick = function () {
      api("GET", "runs/" + runId).then(function (rec) {
        state.run = rec; drawRun(); drawWorkflow();
        if (rec.running || rec.outcome === "starting" || rec.outcome === "running")
          state.poll = setTimeout(tick, 1500);
      }).catch(function (e) { note($("pg-run"), e.message, "bad"); });
    };
    tick();
  }

  var OUTCOME_TEXT = {
    starting: "Starting: opening the tool servers…",
    running: "Running…",
    awaiting_approval: "Paused: a person has to decide.",
    completed: "Completed.",
    handed_off: "Handed off to a person.",
    "refused:invalid_spec": "Refused: the spec is not valid. Validate to see why.",
    "refused:playground_limit": "Refused by a playground limit.",
    "stopped:playground_time_limit": "Stopped: the playground's time limit passed."
  };

  function drawRun() {
    var rec = state.run, box = clear($("pg-run"));
    if (!rec) return;
    var text = OUTCOME_TEXT[rec.outcome] || rec.outcome;
    if (rec.running && rec.outcome !== "starting") text = "Running…";
    box.appendChild(el("p", { class: "pg-run-head" }, [
      el("code", { text: rec.run_id }), "  ", el("strong", { text: text })]));
    if (rec.error) box.appendChild(el("p", { class: "pg-note bad", text: rec.error }));

    (rec.pending || []).forEach(function (p) {
      var what = p.tool_id && p.tool_id.indexOf("WF-") === 0
        ? "The workflow's human step “" + p.operation + "” needs a decision."
        : "The agent wants to call " + p.tool_id + "." + p.operation + ", which needs approval"
          + (p.policy_ids.length ? " (" + p.policy_ids.join(", ") + ")." : ".");
      var card = el("div", { class: "pg-approval" }, [
        el("p", {}, [el("strong", { text: "Approval needed. " }), what]),
        el("p", { class: "pg-sub", text: "Approvers: " + (p.approvers.join(", ") || "a person")
          + ". You are playing that person. The agent cannot approve its own work." }),
        el("div", { class: "pg-buttons" }, [
          el("button", { type: "button", class: "btn btn-primary",
            onclick: function () { decide(rec.run_id, p, "approve"); }, text: "Approve" }),
          el("button", { type: "button", class: "btn",
            onclick: function () { decide(rec.run_id, p, "reject"); }, text: "Reject" })])]);
      box.appendChild(card);
    });

    if ((rec.steps || []).length) {
      var rows = rec.steps.map(function (s) {
        var agent = s.agent_run_id && rec.agent_runs ? rec.agent_runs[s.agent_run_id] : null;
        return el("li", { class: "pg-run-step o-" + String(s.outcome).split(":")[0] }, [
          el("span", { class: "pg-kind", text: s.kind }),
          el("strong", { text: s.step }),
          s.branch ? el("span", { class: "pg-route-label", text: s.branch }) : null,
          el("span", { class: "pg-where", text: "  " + s.outcome }),
          s.tool_id ? el("span", { class: "pg-where", text: "  " + s.tool_id + "." + s.operation }) : null,
          agent ? agentSteps(agent) : null]);
      });
      box.appendChild(el("ol", { class: "pg-run-steps" }, rows));
    }
    if (!rec.running && rec.outcome && rec.outcome !== "starting" &&
        rec.outcome !== "awaiting_approval" && rec.outcome !== "running") {
      box.appendChild(el("p", { class: "pg-sub", text:
        "The record above is what KeelSpec keeps: step ids, policy decisions and outcomes. " +
        "It holds no prompts, no replies and no payment data." }));
    }
  }

  function agentSteps(run) {
    var calls = (run.steps || []).filter(function (s) { return s.kind !== "model"; });
    var models = (run.steps || []).filter(function (s) { return s.kind === "model"; });
    var served = models.map(function (m) { return m.served_model; }).filter(Boolean);
    return el("details", { class: "pg-agent" }, [
      el("summary", { text: "Inside the agent run: " + models.length + " model call(s), "
        + calls.length + " tool or policy step(s), outcome " + run.outcome
        + (served.length ? ", model " + served[served.length - 1] : "") }),
      el("table", { class: "pg-table" }, [
        el("thead", {}, [el("tr", {}, ["#", "kind", "tool.operation", "policy", "outcome"]
          .map(function (h) { return el("th", { text: h }); }))]),
        el("tbody", {}, calls.map(function (s) {
          return el("tr", { class: s.outcome === "denied" ? "denied" : "" }, [
            el("td", { text: String(s.step) }), el("td", { text: s.kind }),
            el("td", { text: s.tool_id ? s.tool_id + "." + s.operation : "" }),
            el("td", { text: (s.policy_effect || "") + (s.policy_ids && s.policy_ids.length
              ? " (" + s.policy_ids.join(", ") + ")" : "") }),
            el("td", { text: s.outcome })]);
        }))])]);
  }

  function decide(runId, p, decision) {
    api("POST", "runs/" + runId + "/decide",
        { approval_run: p.approval_run, step: p.step, decision: decision })
      .then(function () { watch(runId); })
      .catch(function (e) { note($("pg-run"), e.message, "bad"); });
  }

  /* ── inventory and evidence ───────────────────────────────────────────── */
  function inventory() {
    var out = clear($("pg-extra"));
    note(out, "Loading the inventory…");
    api("GET", "inventory").then(function (d) {
      clear(out);
      if (d.error) { note(out, d.error, "bad"); return; }
      var agents = d.agents || [];
      out.appendChild(el("p", { class: "pg-note", text: agents.length +
        " agent(s). This is what a risk or audit team asks for: every agent, what it can touch, and what guards it." }));
      out.appendChild(el("table", { class: "pg-table" }, [
        el("thead", {}, [el("tr", {}, ["agent", "criticality", "owner", "tools", "money operations", "approvers"]
          .map(function (h) { return el("th", { text: h }); }))]),
        el("tbody", {}, agents.map(function (a) {
          return el("tr", {}, [
            el("td", { text: a.id }), el("td", { text: a.criticality || "" }),
            el("td", { text: a.owner || "" }),
            el("td", { text: (a.tools || []).map(function (t) { return t.id || t; }).join(", ") }),
            el("td", { text: (a.money_operations || []).map(function (m) {
              return (m.operation || m.id || "") + " [" + (m.guard || "") + "]"; }).join(", ") }),
            el("td", { text: (a.approvers || []).join(", ") })]);
        }))]));
    }).catch(function (e) { note(out, e.message, "bad"); });
  }

  function evidence() {
    var out = clear($("pg-extra"));
    note(out, "Making an evidence record…");
    api("POST", "evidence").then(function (d) {
      clear(out);
      if (d.error) { note(out, d.error, "bad"); return; }
      var counts = Object.keys(d.artifacts || {}).map(function (k) {
        return k + ": " + d.artifacts[k].length; }).join(", ");
      out.appendChild(el("p", { class: "pg-note", text:
        "A content-addressed record of exactly what was checked: every file's SHA-256, the "
        + "bundle, the result. Store it with a release and anyone can re-verify it later." }));
      out.appendChild(el("p", { class: "pg-sub", text: counts }));
      out.appendChild(el("pre", { class: "pg-json", text: JSON.stringify(d, null, 2).slice(0, 6000) }));
    }).catch(function (e) { note(out, e.message, "bad"); });
  }

  /* ── the factory ──────────────────────────────────────────────────────── */
  var FACTORY_DEFAULTS = { copy: "low", fx: "low", cards: "high", dep: false, ai: true,
                           max: 300, esc: "src/payments/**", approver: "yes", tamper: true };

  function factoryDefaults() {
    var d = FACTORY_DEFAULTS;
    $("pg-f-copy").value = d.copy; $("pg-f-fx").value = d.fx; $("pg-f-cards").value = d.cards;
    $("pg-f-dep").checked = d.dep; $("pg-f-ai").checked = d.ai; $("pg-f-max").value = d.max;
    $("pg-f-esc").value = d.esc; $("pg-f-approver").value = d.approver;
    $("pg-f-tamper").checked = d.tamper;
    clear($("pg-factory-out"));
  }

  function factorySettings() {
    return {
      risk: { "FEAT-copy-fix": $("pg-f-copy").value, "FEAT-fx-rounding": $("pg-f-fx").value,
              "FEAT-card-limits": $("pg-f-cards").value },
      dependency: $("pg-f-dep").checked,
      ai_approval: $("pg-f-ai").checked,
      max_diff_lines: parseInt($("pg-f-max").value, 10) || 0,
      escalate: $("pg-f-esc").value.split("\n").map(function (l) { return l.trim(); })
        .filter(Boolean),
      approver: $("pg-f-approver").value,
      tamper: $("pg-f-tamper").checked
    };
  }

  function mergeNote(title, mc) {
    return el("p", { class: "pg-note " + (mc.ok ? "ok" : "warn") }, [
      el("strong", { text: title + " " }),
      mc.ok ? "merge-check passes: the pull request may merge without a person's review."
            : "merge-check fails, so the pull request waits for a person: "
              + (mc.reasons || []).join("; ")]);
  }

  function drawFactory(r) {
    var out = clear($("pg-factory-out"));
    var ai = r.features.filter(function (f) { return f.route === "ai"; }).length;
    out.appendChild(el("p", { class: "pg-note ok", text: "The line proposed " + r.features.length
      + " change(s): " + ai + " approved by the AI approver, " + (r.features.length - ai)
      + " waiting for a person." }));
    out.appendChild(el("div", { class: "pg-feats" }, r.features.map(function (f) {
      var reasons = f.route === "ai"
        ? ["every critic answered and none refuted", "checks: " + f.checks.map(function (c) {
            return c.kind + " " + (c.ok ? "passed" : "failed"); }).join(", "),
           "no escalation rule hit; " + f.lines + " changed line(s) is under the limit",
           "then the AI approver was asked, and said yes"]
        : f.reasons.map(function (x) {
            return x.indexOf("stub approver") >= 0
              ? "the AI approver was asked and said no (scripted)" : x; });
      return el("div", { class: "pg-feat" + (f.route === "ai" ? " ai" : "") }, [
        el("h3", { text: f.feature }),
        el("div", { class: "pg-sub", text: f.title }),
        el("div", { class: "pg-sub", text: "tier " + f.tier + " · " + f.files.join(", ")
          + " · " + f.lines + " line(s)" }),
        el("span", { class: "pg-badge", text: f.route === "ai" ? "AI approver" : "a person" }),
        el("ul", {}, reasons.map(function (x) { return el("li", { text: x }); }))]);
    })));
    if (r.merge_check) {
      out.appendChild(mergeNote("CI on keelspec/" + r.merge_check.feature + ":", r.merge_check));
      if (r.tamper) out.appendChild(mergeNote("After one more commit to "
        + r.tamper.file + ":", r.tamper));
    } else {
      out.appendChild(el("p", { class: "pg-note", text: "Nothing was AI-approved, so there "
        + "is no branch for merge-check to wave through. Every pull request waits for a person." }));
    }
    var more = function (title, text, open) {
      var d = el("details", { class: "pg-more" }, [el("summary", { text: title }),
        el("pre", { class: "pg-pre", text: text })]);
      if (open) d.open = true;
      return d;
    };
    out.appendChild(more("The ledger (keelspec line)", r.ledger || ""));
    out.appendChild(more("The config these settings wrote", r.config || ""));
    out.appendChild(more("What kaizen suggests", r.kaizen || ""));
    out.appendChild(more("Every command and its output", (r.transcript || []).map(function (t) {
      return "$ " + t.command + "\n" + (t.output || "").trim();
    }).join("\n\n")));
    if (typeof r.runs_left === "number")
      out.appendChild(el("p", { class: "pg-sub", text: r.runs_left + " factory run(s) left today." }));
  }

  function runFactory() {
    var btn = $("pg-factory-run"), out = $("pg-factory-out");
    busy(btn, true);
    note(out, "Running three features down the line, each in its own worktree…");
    api("POST", "factory", { settings: factorySettings() }).then(drawFactory)
      .catch(function (e) { note(out, e.message, "bad"); })
      .then(function () { busy(btn, false); });
  }

  function showTab(name) {
    ["agents", "factory"].forEach(function (t) {
      $("pg-tab-" + t).setAttribute("aria-selected", String(t === name));
      $("pg-view-" + t).hidden = t !== name;
    });
  }

  /* ── start ────────────────────────────────────────────────────────────── */
  function loadConfig() {
    return api("GET", "config").then(function (c) {
      state.config = c;
      var sel = clear($("pg-case"));
      Object.keys(c.cases).forEach(function (k) {
        sel.appendChild(el("option", { value: k, text: k + " — " + c.cases[k] }));
      });
      runLimits();
    });
  }

  function start() {
    $("pg-tab-agents").addEventListener("click", function () {
      showTab("agents"); history.replaceState(null, "", location.pathname); });
    $("pg-tab-factory").addEventListener("click", function () {
      showTab("factory"); history.replaceState(null, "", "#factory"); });
    $("pg-factory-form").addEventListener("submit", function (e) { e.preventDefault(); });
    $("pg-factory-run").addEventListener("click", runFactory);
    $("pg-factory-defaults").addEventListener("click", factoryDefaults);
    if (location.hash === "#factory") showTab("factory");
    $("pg-editor").addEventListener("input", function () { state.dirty = true; });
    $("pg-save").addEventListener("click", save);
    $("pg-new").addEventListener("click", newFile);
    $("pg-delete").addEventListener("click", del);
    $("pg-reset").addEventListener("click", reset);
    $("pg-validate").addEventListener("click", validate);
    $("pg-simulate").addEventListener("click", simulate);
    $("pg-run-btn").addEventListener("click", startRun);
    $("pg-inventory").addEventListener("click", inventory);
    $("pg-evidence").addEventListener("click", evidence);
    $("pg-gate-form").addEventListener("submit", unlock);
    $("pg-gate-cancel").addEventListener("click", function () { $("pg-gate").hidden = true; });
    window.addEventListener("beforeunload", function (e) {
      if (state.dirty) { e.preventDefault(); e.returnValue = ""; }
    });
    api("POST", "session").then(function () {
      $("pg-app").hidden = false; $("pg-loading").hidden = true;
      return Promise.all([loadConfig(), loadFiles(false), loadWorkflow()]);
    }).then(function () {
      return api("GET", "runs").then(function (d) {
        var last = (d.runs || []).slice(-1)[0];
        if (last) watch(last.run_id);
      });
    }).catch(function (e) {
      note($("pg-loading"), "The playground is not available right now (" + e.message + ").", "bad");
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
