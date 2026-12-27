/* keelspec ui. Reads /api/* on the local server. Everything from the server is
   inserted as text, never as HTML. */
(function () {
  "use strict";
  var TOKEN = document.querySelector('meta[name="keelspec-token"]').content;
  var CAN_DECIDE = document.querySelector('meta[name="keelspec-can-decide"]').content === "true";
  var main = document.getElementById("main");
  var cache = { workflows: null };

  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v == null || v === false) return;
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k.slice(0, 2) === "on") n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : v);
    });
    (kids || []).forEach(function (c) {
      if (c == null || c === false) return;
      n.appendChild(typeof c === "string" || typeof c === "number"
        ? document.createTextNode(String(c)) : c);
    });
    return n;
  }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); return n; }
  function show(kids) { clear(main); kids.forEach(function (k) { if (k) main.appendChild(k); }); }
  function note(text, kind) { return el("p", { class: "note " + (kind || ""), text: text }); }
  function pill(text) {
    var key = String(text || "").split(":")[0];
    return el("span", { class: "pill o-" + key, text: text || "" });
  }
  function when(s) { return s ? String(s).replace("T", " ").replace("Z", " UTC") : ""; }

  function api(path, body) {
    var opts = { headers: { "X-KeelSpec-Token": TOKEN, "Accept": "application/json" } };
    if (body !== undefined) {
      opts.method = "POST";
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    return fetch(path, opts).then(function (r) {
      return r.json().then(function (d) {
        if (!r.ok || (d && d.error && !Array.isArray(d))) throw new Error(d.error || r.status);
        return d;
      });
    });
  }

  function table(headers, rows) {
    return el("table", {}, [
      el("thead", {}, [el("tr", {}, headers.map(function (h) { return el("th", { text: h }); }))]),
      el("tbody", {}, rows)]);
  }

  /* ── overview ─────────────────────────────────────────────────────────── */
  function overview() {
    return api("/api/overview").then(function (o) {
      document.getElementById("project").textContent = o.project;
      badge(o.pending);
      var g = o.gate;
      var counts = Object.keys(o.counts).map(function (k) { return k + " " + o.counts[k]; });
      var cards = el("div", { class: "cards" }, [
        el("a", { class: "card " + (g.result === "pass" ? "ok" : "bad"), href: "#overview" }, [
          el("div", { class: "big", text: g.result === "pass" ? "Valid" : "Not valid" }),
          el("div", { class: "label", text: g.errors + " error(s), " + g.warnings +
            " warning(s): what CI says now" })]),
        el("a", { class: "card " + (o.pending ? "warn" : ""), href: "#approvals" }, [
          el("div", { class: "big", text: o.pending }),
          el("div", { class: "label", text: "approval(s) waiting for a person" })]),
        el("a", { class: "card", href: "#runs" }, [
          el("div", { class: "big", text: o.runs }),
          el("div", { class: "label", text: "run record(s)" })]),
        el("a", { class: "card", href: "#inventory" }, [
          el("div", { class: "big", text: o.counts.agents || 0 }),
          el("div", { class: "label", text: "agent(s) in the inventory" })])]);
      var findings = (g.findings || []).length ? el("ul", { class: "findings" },
        g.findings.map(function (f) {
          return el("li", {}, [pill(f.severity === "error" ? "fail" : "pending"), " ",
            el("code", { text: f.code }), " ", f.message, " ",
            el("span", { class: "muted", text: f.where || "" })]);
        })) : null;
      show([el("h1", { text: "Overview" }),
        el("p", { class: "lede", text: "The spec in this repository and what has run. " +
          counts.join(" · ") }),
        cards,
        findings ? el("h2", { text: "What the gate reports" }) : null, findings]);
    });
  }

  function badge(n) {
    var b = document.getElementById("badge");
    b.hidden = !n; b.textContent = n || "";
  }

  /* ── approvals ────────────────────────────────────────────────────────── */
  function approvals() {
    return api("/api/approvals").then(function (a) {
      badge(a.pending.length);
      var name = localStorage.getItem("keelspec-approver") || "";
      var input = el("input", { type: "text", id: "by", value: name, maxlength: "120",
        placeholder: "Your name, as it should appear on the record",
        "aria-label": "Your name" });
      input.addEventListener("change", function () {
        localStorage.setItem("keelspec-approver", input.value.trim());
      });
      var cards = a.pending.map(function (r) { return approvalCard(r, input); });
      var decided = a.decided.length ? table(["run", "step", "operation", "decision", "by", "when"],
        a.decided.map(function (r) {
          return el("tr", {}, [el("td", {}, [el("code", { text: r.run_id })]),
            el("td", { text: r.step }), el("td", { text: r.tool_id + "." + r.operation }),
            el("td", {}, [pill(r.status)]), el("td", { text: r.approved_by }),
            el("td", { text: when(r.approved_at) })]);
        })) : null;
      show([el("h1", { text: "Approvals" }),
        el("p", { class: "lede", text: "Operations the policies say a person must approve. " +
          "The agent stopped before calling them, and cannot approve its own work." }),
        CAN_DECIDE ? el("div", { class: "row" }, [el("label", { for: "by", text: "Signing as" }), input])
          : note("This page is served on a network address, so it is read-only. Sign with " +
                 "keelspec approvals approve|reject, or open keelspec ui on 127.0.0.1.", "warn"),
        cards.length ? el("div", {}, cards) : note("Nothing is waiting for approval.", "ok"),
        decided ? el("h2", { text: "Recently decided" }) : null, decided]);
    });
  }

  function approvalCard(r, input) {
    var msg = el("div");
    var isWorkflow = String(r.tool_id || "").indexOf("WF-") === 0;
    function decide(decision) {
      var by = input.value.trim();
      if (!by) { clear(msg).appendChild(note("Type your name first: it goes on the record.", "bad")); input.focus(); return; }
      localStorage.setItem("keelspec-approver", by);
      api("/api/approvals/decide", { run_id: r.run_id, step: r.step, decision: decision, by: by })
        .then(function (d) {
          clear(card).appendChild(el("div", {}, [
            el("h3", {}, [pill(d.status), " ", r.tool_id + "." + r.operation]),
            el("p", { text: (d.status === "approved" ? "Approved" : "Rejected") + " by " +
              d.approved_by + ". The run is still paused. Resume it where agents run:" }),
            el("span", { class: "cmd", text: d.next })]));
          api("/api/overview").then(function (o) { badge(o.pending); });
        })
        .catch(function (e) { clear(msg).appendChild(note(e.message, "bad")); });
    }
    var card = el("div", { class: "approval" }, [
      el("h3", { text: isWorkflow ? "Workflow step “" + r.operation + "” needs a decision"
        : r.tool_id + "." + r.operation + " needs approval" }),
      el("dl", {}, [
        el("dt", { text: "Run" }), el("dd", {}, [el("a", { href: "#runs/" + r.run_id, text: r.run_id })]),
        el("dt", { text: isWorkflow ? "Workflow" : "Agent" }), el("dd", { text: r.agent_id || "" }),
        el("dt", { text: "Step" }), el("dd", { text: r.step }),
        el("dt", { text: "Policies" }), el("dd", { text: (r.policy_ids || []).join(", ") || "the workflow's human step" }),
        el("dt", { text: "May approve" }), el("dd", { text: (r.approvers || []).join(", ") || "anyone" }),
        r.summary_text ? el("dt", { text: "Arguments" }) : null,
        r.summary_text ? el("dd", { text: r.summary_text }) : null]),
      el("p", { class: "muted", text: r.summary_text
        ? "Only the arguments " + r.tool_id + " lists for approvers are shown, masked as the " +
          "agent's policies require. Anything else about the case, check in your own system."
        : "KeelSpec records hold no content, and " + (isWorkflow ? "this step" : r.tool_id) +
          " lists no arguments for approvers, so none are shown here. Check the case in your " +
          "own system before you sign." }),
      CAN_DECIDE ? el("div", { class: "row" }, [
        el("button", { class: "primary", type: "button", text: "Approve",
          onclick: function () { decide("approve"); } }),
        el("button", { class: "danger", type: "button", text: "Reject",
          onclick: function () { decide("reject"); } })]) : null,
      msg]);
    return card;
  }

  /* ── workflows ────────────────────────────────────────────────────────── */
  function routes(step) {
    var out = [];
    if (step.next) out.push(["next", step.next]);
    if (step.choices) Object.keys(step.choices).forEach(function (k) { out.push([k, step.choices[k]]); });
    ["then", "else", "approved", "rejected"].forEach(function (k) {
      if (typeof step[k] === "string") out.push([k, step[k]]);
    });
    if (step.timeout && typeof step.timeout === "object" && step.timeout.next)
      out.push(["timeout", step.timeout.next]);
    return out;
  }

  function detail(step) {
    if (step.kind === "agent") return step.agent || "";
    if (step.kind === "tool") return (step.tool || "") + "." + (step.operation || "");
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
    if (step.kind === "handoff") return "to " + (step.to || "a person");
    if (step.kind === "decision") return "the model picks one of the routes";
    return "";
  }

  function diagram(wf, run) {
    var walked = {}, here = null;
    if (run) {
      (run.path || []).forEach(function (p) { walked[p.split(":")[0]] = true; });
      (run.steps || []).forEach(function (s) { if (s.outcome === "awaiting_approval") here = s.step; });
    }
    return el("div", { class: "flow" }, (wf.steps || []).map(function (step) {
      var cls = "step k-" + step.kind + (walked[step.id] ? " walked" : "") +
        (here === step.id ? " here" : "") + (step._money ? " money" : "");
      return el("div", { class: cls }, [
        el("span", { class: "kind", text: step.kind }),
        el("div", {}, [
          el("strong", { text: step.id }), el("span", { class: "detail", text: detail(step) }),
          step._money ? el("span", { class: "money-why", text: "moves money: " + step._money }) : null,
          el("div", { class: "routes" }, routes(step).map(function (p) {
            return el("span", {}, [el("span", { class: "lbl", text: p[0] }), " → " + p[1]]);
          }))])]);
    }));
  }

  function workflows(selected) {
    return api("/api/workflows").then(function (d) {
      cache.workflows = d.workflows;
      if (!d.workflows.length) {
        show([el("h1", { text: "Workflows" }), note("No workflows. They need presets: [agents, workflows].")]);
        return;
      }
      var wf = d.workflows.filter(function (w) { return w.id === selected; })[0] || d.workflows[0];
      show([el("h1", { text: "Workflows" }),
        el("p", { class: "lede", text: "Each workflow as declared in the repository. The " +
          "workflow fixes the route; agents decide only inside their own steps." }),
        el("div", { class: "picker" }, d.workflows.map(function (w) {
          return el("button", { type: "button", class: w.id === wf.id ? "on" : "", text: w.id,
            onclick: function () { location.hash = "workflows/" + w.id; } });
        })),
        el("h2", { text: (wf.title || wf.id) }),
        wf.purpose ? el("p", { class: "muted", text: wf.purpose }) : null,
        el("p", { class: "legend" }, [el("span", { class: "l-money", text: "moves money" })]),
        diagram(wf)]);
    });
  }

  /* ── the line ─────────────────────────────────────────────────────────── */
  function line() {
    return api("/api/line").then(function (d) {
      var ids = Object.keys(d.ledger).sort();
      var board = ids.map(function (f) {
        var e = d.ledger[f], status = e.status || "";
        var who = status === "proposed" ? (e.approval === "ai" ? "AI-approved" : "needs review") : "";
        return el("tr", {}, [el("td", {}, [el("strong", { text: f })]),
          el("td", {}, [pill(status)]), el("td", { text: who }),
          el("td", { text: e.tier || "" }),
          el("td", {}, e.branch ? [el("code", { text: e.branch })] : []),
          el("td", { class: "muted", text: e.note || "" })]);
      });
      var rows = d.runs.map(function (r) {
        var route = r.route === "ai" ? pill("approved") : r.route === "human" ? pill("pending") : "";
        var why = r.route === "ai" ? "AI approver: " + r.approver : (r.reasons || []).join("; ");
        var checks = (r.checks || []).map(function (c) { return c.kind + (c.ok ? " ✓" : " ✗"); });
        return el("tr", {}, [el("td", {}, [el("code", { text: r.run })]),
          el("td", {}, [pill(r.status)]), el("td", { text: r.tier }),
          el("td", {}, [route, el("div", { class: "muted", text: why })]),
          el("td", { text: r.files ? r.files + " file(s), " + r.lines + " line(s)" : "" }),
          el("td", { text: (r.escalations || []).join(", ") }),
          el("td", { text: checks.join(" ") + (r.artifacts ? " · " + r.artifacts + " artifact(s)" : "") })]);
      });
      show([el("h1", { text: "The line" }),
        el("p", { class: "lede", text: "Features in flight, from the ledger keelspec line keeps, " +
          "and every orchestrator run with who must approve it. A change goes to the AI " +
          "approver only when the change review finds it low risk; anything else waits for a person." }),
        d.awaiting_review.length ? note(d.awaiting_review.length + " proposal(s) waiting for a person: " +
          d.awaiting_review.join(", "), "warn") : null,
        el("h2", { text: "Ledger" }),
        board.length ? table(["feature", "status", "approval", "tier", "branch", "note"], board)
          : note("No ledger yet. keelspec line FEAT-a FEAT-b runs several features at once."),
        el("h2", { text: "Runs" }),
        rows.length ? table(["run", "status", "tier", "approval", "change", "escalations", "checks"], rows)
          : note("No orchestrator runs yet. keelspec orchestrate FEAT-x makes one.")]);
    });
  }

  /* ── runs ─────────────────────────────────────────────────────────────── */
  function runs() {
    return api("/api/runs").then(function (d) {
      var rows = d.runs.map(function (r) {
        return el("tr", { class: "click" + (r.inside_workflow ? " sub" : ""),
          onclick: function () { location.hash = "runs/" + r.run_id; } }, [
          el("td", {}, [el("code", { text: r.run_id })]),
          el("td", { text: r.kind + (r.inside_workflow ? " (in a workflow)" : "") }),
          el("td", { text: r.target }), el("td", {}, [pill(r.outcome)]),
          el("td", { text: r.steps }), el("td", { text: when(r.started_at) })]);
      });
      show([el("h1", { text: "Runs" }),
        el("p", { class: "lede", text: "Every governed run on this machine, newest first. " +
          "Records hold step ids, policy decisions and outcomes, never prompts or data." }),
        rows.length ? table(["run", "kind", "workflow / agent", "outcome", "steps", "started"], rows)
          : note("No runs yet. keelspec run AGENT-x \"...\" or keelspec run WF-x '{...}' makes one.")]);
    });
  }

  function agentSteps(rec) {
    return table(["#", "kind", "tool.operation", "policy decision", "model", "outcome"],
      (rec.steps || []).map(function (s) {
        return el("tr", { class: s.outcome === "denied" ? "denied" : "" }, [
          el("td", { text: s.step }), el("td", { text: s.kind }),
          el("td", { text: s.tool_id ? s.tool_id + "." + s.operation : "" }),
          el("td", {}, [s.policy_effect ? pill(s.policy_effect) : null, " ",
            (s.policy_ids || []).join(", "), s.policy_reason ? el("div", { class: "muted", text: s.policy_reason }) : null]),
          el("td", { text: s.served_model || "" }), el("td", {}, [pill(s.outcome)])]);
      }));
  }

  function runDetail(id) {
    var wfs = cache.workflows ? Promise.resolve({ workflows: cache.workflows }) : api("/api/workflows");
    return Promise.all([api("/api/runs/" + encodeURIComponent(id)), wfs]).then(function (both) {
      var rec = both[0], wf = null;
      cache.workflows = both[1].workflows;
      var parts = [el("p", { class: "back" }, [el("a", { href: "#runs", text: "← All runs" })]),
        el("h1", {}, [rec.kind === "workflow" ? "Workflow run " : "Agent run ", el("code", { text: rec.run_id })]),
        el("p", {}, [pill(rec.outcome), "  ", rec.workflow_id || rec.agent_id, "  ",
          el("span", { class: "muted", text: when(rec.started_at) + (rec.ended_at ? " → " + when(rec.ended_at) : "") })])];
      if (rec.outcome === "awaiting_approval")
        parts.push(note("Paused for a person. Decide it under Approvals, then resume with: keelspec run --resume " + rec.run_id, "warn"));
      if (rec.kind === "workflow") {
        wf = cache.workflows.filter(function (w) { return w.id === rec.workflow_id; })[0];
        parts.push(el("h2", { text: "Route" }),
          el("p", { class: "legend" }, [el("span", { class: "l-walked", text: "walked" }),
            el("span", { class: "l-here", text: "paused here" }), el("span", { class: "l-money", text: "moves money" })]));
        if (wf) parts.push(diagram(wf, rec));
        parts.push(el("h2", { text: "Steps" }), table(["#", "step", "kind", "branch", "outcome", "agent run"],
          (rec.steps || []).map(function (s) {
            return el("tr", {}, [el("td", { text: s.n }), el("td", {}, [el("code", { text: s.step })]),
              el("td", { text: s.kind }), el("td", { text: s.branch || "" }), el("td", {}, [pill(s.outcome)]),
              el("td", {}, [s.agent_run_id ? el("a", { href: "#runs/" + s.agent_run_id, text: s.agent_run_id }) : null])]);
          })));
        Object.keys(rec.agent_runs || {}).forEach(function (rid) {
          var a = rec.agent_runs[rid];
          if (a && !a.error) parts.push(el("details", {}, [
            el("summary", { text: "Inside agent run " + rid + " (" + a.agent_id + ", " + a.outcome + ")" }),
            agentSteps(a)]));
        });
      } else {
        var used = rec.budgets_used || {};
        parts.push(el("p", { class: "muted", text: "Budgets used: " + Object.keys(used).map(function (k) {
          return k + " " + used[k]; }).join(", ") }), agentSteps(rec));
      }
      show(parts);
    });
  }

  /* ── inventory ────────────────────────────────────────────────────────── */
  function inventory() {
    return api("/api/inventory").then(function (d) {
      var rows = (d.agents || []).map(function (a) {
        return el("tr", {}, [el("td", {}, [el("strong", { text: a.id })]),
          el("td", { text: a.owner || "" }), el("td", {}, [pill(a.criticality)]),
          el("td", { text: (a.tools || []).map(function (t) { return t.id || t; }).join(", ") }),
          el("td", {}, (a.money_operations || []).map(function (m) {
            return el("div", {}, [(m.operation || m.id || "") + " ", pill(m.guard)]);
          })),
          el("td", { text: (a.approvers || []).join(", ") }),
          el("td", { text: (a.data_classes || []).join(", ") }),
          el("td", { text: a.status || "" })]);
      });
      show([el("h1", { text: "Agent inventory" }),
        el("p", { class: "lede", text: "Every agent, what it may touch and what guards it. " +
          "Derived from the repository, never typed in, so it cannot drift: the same rows as " +
          "keelspec inventory --format csv." }),
        rows.length ? table(["agent", "owner", "risk", "tools", "money operations", "approvers", "data", "status"], rows)
          : note("No agents.")]);
    });
  }

  /* ── evidence ─────────────────────────────────────────────────────────── */
  function evidence() {
    return api("/api/evidence").then(function (d) {
      var rows = d.records.map(function (r) {
        var out = el("td");
        return el("tr", {}, [el("td", {}, [el("code", { text: r.file })]),
          el("td", { text: when(r.generated_at) }), el("td", {}, [el("code", { text: (r.commit || "").slice(0, 10) })]),
          el("td", {}, [pill(r.result || r.error)]),
          el("td", { text: r.simulation ? r.simulation.passed + "/" + r.simulation.scenarios : "" }),
          el("td", {}, [el("button", { type: "button", text: "Verify", onclick: function () {
            clear(out).appendChild(document.createTextNode("…"));
            api("/api/evidence/verify?file=" + encodeURIComponent(r.file)).then(function (v) {
              clear(out).appendChild(v.verified ? pill("pass") : el("div", {}, [pill("fail"),
                el("div", { class: "muted", text: (v.problems || []).slice(0, 5).join("; ") })]));
            }).catch(function (e) { clear(out).appendChild(document.createTextNode(e.message)); });
          } })]), out]);
      });
      show([el("h1", { text: "Evidence" }),
        el("p", { class: "lede", text: "Content-addressed records of what was checked: every " +
          "file's digest, the result and the simulation. Verify recomputes the digests " +
          "against the tree as it is now." }),
        rows.length ? table(["file", "made", "commit", "result", "scenarios", "", "verified"], rows)
          : note("No evidence records in .keelspec/evidence. keelspec simulate --evidence makes one.")]);
    });
  }

  /* ── routing ──────────────────────────────────────────────────────────── */
  function route() {
    var h = (location.hash || "#overview").slice(1).split("/");
    var tab = h[0] || "overview", arg = h.slice(1).join("/");
    Array.prototype.forEach.call(document.querySelectorAll(".tabs a"), function (a) {
      a.classList.toggle("on", a.getAttribute("data-tab") === tab);
    });
    var go = { overview: overview, approvals: approvals, inventory: inventory, evidence: evidence,
      line: line,
      workflows: function () { return workflows(arg); },
      runs: function () { return arg ? runDetail(arg) : runs(); } }[tab] || overview;
    go().catch(function (e) { show([note("Could not load this page: " + e.message, "bad")]); });
  }

  window.addEventListener("hashchange", route);
  route();
  api("/api/overview").then(function (o) {
    document.getElementById("project").textContent = o.project; badge(o.pending);
  }).catch(function () {});
})();
