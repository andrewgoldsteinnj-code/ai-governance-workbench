(function () {
  "use strict";
  const D = globalThis.WORKBENCH_DATA;
  const E = globalThis.WorkbenchEngine;
  const $ = (id) => document.getElementById(id);

  const PEOPLE = [
    { email: "dana.requester@example.test", name: "Dana", role: "requester" },
    { email: "alex.requester@example.test", name: "Alex", role: "requester" },
    { email: "riley.reviewer@example.test", name: "Riley", role: "reviewer" },
    { email: "sam.reviewer@example.test", name: "Sam", role: "reviewer" },
  ];
  const REVIEWERS = PEOPLE.filter((p) => p.role === "reviewer").map((p) => p.email);
  const nameOf = (email) => (PEOPLE.find((p) => p.email === email) || { name: email }).name;

  function el(tag, props, children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (k === "class") node.className = v;
      else node.setAttribute(k, v);
    }
    for (const child of children || []) node.append(child);
    return node;
  }
  const text = (s) => document.createTextNode(String(s));

  let wb, user, selected, answers, busy = false, offsetDays = 0;
  const DAY_MS = 86400000;

  // ---- starting state: two requests already decided, like the recorded demo -----
  async function seed() {
    const dana = PEOPLE[0].email, riley = PEOPLE[2].email;
    const examples = [
      ["Scout", "Scout AI Ltd (fictional)", "Reads supplier files and drafts and sends customer emails for customer success.",
        ["internal", "customer"], "autonomous", "department", "scout", "reject",
        "Four hard stops: no tool-call logs, every tool on for every agent, no incident notice in the contract, and our data is not contractually excluded from training."],
      ["Clearpath Notes", "Clearpath (fictional)", "Summarizes internal meetings and posts notes to the team channel.",
        ["internal"], "read", "department", "clearpath", "conditional",
        "Approved if: the vendor adds change notice for AI features to the contract, and we set retention to the shortest option."],
    ];
    for (const [tool, vendor, use, classes, autonomy, scope, key, decision, note] of examples) {
      const rid = await wb.submit(dana, { tool_name: tool, vendor, use_case: use, data_classes: classes, autonomy, scope }, true);
      await wb.assess(riley, rid, answerForm(D.examples[key]));
      await wb.decide(riley, rid, decision, note, "");
    }
    // One sample acceptance, so the register is not empty. Sixty days out: use +30 days to see it expiring, +90 to see it reopened.
    await wb.acceptRisk(riley, {
      title: "Sample: Clearpath retention left at 90 days",
      risk: "Clearpath keeps meeting summaries for 90 days. The shortest option is 30 days and needs a contract change that is not signed yet.",
      owner: "Pat Owner (fictional)",
      compensating_control: "A reviewer deletes Clearpath summaries older than 30 days by hand each month, and the team channel posts no customer data.",
      expires_on: E.addDays(wb.today(), 60), request_id: "2",
    });
  }

  function answerForm(map) {
    const form = {};
    for (const q of D.questions) {
      const [a, n] = map[q.id] || ["unknown", ""];
      form["a_" + q.id] = a;
      form["n_" + q.id] = n;
    }
    return form;
  }
  function blankAnswers() {
    const m = {};
    for (const q of D.questions) m[q.id] = ["unknown", ""];
    return m;
  }

  async function reset() {
    offsetDays = 0;
    wb = new E.Workbench(D, REVIEWERS, { clock: () => new Date(Date.now() + offsetDays * DAY_MS) });
    selected = null;
    answers = blankAnswers();
    await seed();
    say("", null);
    await render();
  }

  // ---- messages -------------------------------------------------------------------------
  function say(msg, kind) {
    const box = $("message");
    box.hidden = !msg;
    box.textContent = msg;
    box.className = "message " + (kind || "");
  }
  async function attempt(fn, okMessage) {
    if (busy) return;
    busy = true;
    try {
      const result = await fn();
      say(okMessage(result), "ok");
    } catch (e) {
      if (e instanceof E.PolicyError) say((e.status === 403 ? "Refused and logged: " : "Not done: ") + e.message, e.status === 403 ? "denied" : "denied");
      else throw e;
    } finally {
      busy = false;
    }
    await render();
  }

  // ---- intake form ------------------------------------------------------------------------
  function buildIntake() {
    for (const [key, label] of Object.entries(D.labels.data)) {
      $("f-data").append(el("label", { class: "check" }, [el("input", { type: "checkbox", value: key }), text(" " + label)]));
    }
    $("f-data").querySelector("input[value=internal]").checked = true;
    $("f-data").querySelector("input[value=customer]").checked = true;
    for (const [key, label] of Object.entries(D.labels.autonomy)) $("f-autonomy").append(el("option", { value: key }, [label]));
    for (const [key, label] of Object.entries(D.labels.scope)) $("f-scope").append(el("option", { value: key }, [label]));
    $("f-autonomy").value = "read";
    $("f-scope").value = "department";
    $("intake").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const form = {
        tool_name: $("f-tool").value, vendor: $("f-vendor").value, use_case: $("f-use").value,
        data_classes: Array.from($("f-data").querySelectorAll("input:checked")).map((i) => i.value),
        autonomy: $("f-autonomy").value, scope: $("f-scope").value,
      };
      attempt(async () => { const rid = await wb.submit(user, form); selected = rid; return rid; },
        (rid) => "Request " + rid + " submitted. Its first risk tier is " + wb.getRequest(rid).inherent_tier + ".");
    });
  }

  // ---- views -------------------------------------------------------------------------------
  function visibleRequests() {
    return wb.requests.filter((r) => wb.isReviewer(user) || r.requester === user).slice().reverse();
  }

  function tierSpan(t) { return el("span", { class: "tier " + t }, [t]); }

  function renderRequests() {
    const rows = visibleRequests();
    if (!rows.length) { $("requests").replaceChildren(el("p", { class: "meta" }, ["You have no requests yet. Submit one above."])); return; }
    const table = el("table", {}, [
      el("thead", {}, [el("tr", {}, ["#", "Tool", "Requested by", "State", "Tier", ""].map((h) => el("th", {}, [h])))]),
      el("tbody", {}, rows.map((r) => {
        const open = el("button", { type: "button" }, ["Open"]);
        open.addEventListener("click", () => { selected = r.id; renderDetail(); });
        return el("tr", {}, [el("td", {}, [r.id]), el("td", {}, [r.tool_name]), el("td", {}, [nameOf(r.requester)]),
          el("td", {}, [r.state]), el("td", {}, [tierSpan(r.final_tier)]), el("td", {}, [open])]);
      })),
    ]);
    $("requests").replaceChildren(table);
  }

  function dl(pairs) {
    const list = el("dl", {});
    for (const [k, v] of pairs) { list.append(el("dt", {}, [k]), el("dd", {}, [v])); }
    return list;
  }

  function renderDetail() {
    const box = $("detail");
    const req = selected ? wb.getRequest(selected) : null;
    if (!req || !(wb.isReviewer(user) || req.requester === user)) { box.replaceChildren(); return; }
    const kids = [el("h3", {}, ["Request " + req.id + ": " + req.tool_name])];
    const pairs = [
      ["Vendor", req.vendor], ["Use", req.use_case], ["Data", req.data_classes.map((c) => D.labels.data[c]).join("; ")],
      ["Can do", D.labels.autonomy[req.autonomy]], ["Used by", D.labels.scope[req.scope]],
      ["Requested by", nameOf(req.requester)], ["State", req.state], ["First tier (from the form)", tierSpan(req.inherent_tier)],
    ];
    if (req.vendor_tier) {
      pairs.push(["Vendor score", req.vendor_risk_pct + "% risk, " + req.vendor_tier + " (0 is best). Assessed by " + nameOf(req.assessed_by)]);
      pairs.push(["Final tier", tierSpan(req.final_tier)]);
      pairs.push(["Hard stops", req.hard_stops.length ? req.hard_stops.map((id) => id + ": " + D.questions.find((q) => q.id === id).question).join(" | ") : "none"]);
    }
    if (req.decision_by) {
      pairs.push(["Decision", req.state + " by " + nameOf(req.decision_by) + ". " + req.decision_note]);
      if (req.risk_acceptance) pairs.push(["Risk acceptance", req.risk_acceptance]);
      if (req.review_due) pairs.push(["Review again by", req.review_due]);
    }
    kids.push(dl(pairs));
    if (req.state === "submitted" || req.state === "assessed") {
      kids.push(assessBlock(req));
    }
    if (req.state === "assessed") kids.push(decideBlock(req));
    box.replaceChildren(el("div", { class: "card" }, kids));
  }

  function assessBlock(req) {
    const presets = el("p", {}, []);
    for (const [label, fn] of [
      ["Fill in a weak vendor (Scout's answers)", () => D.examples.scout],
      ["Fill in a mixed vendor (Clearpath's answers)", () => D.examples.clearpath],
      ["Answer yes to everything", () => Object.fromEntries(D.questions.map((q) => [q.id, ["yes", ""]]))],
    ]) {
      const b = el("button", { type: "button" }, [label]);
      b.addEventListener("click", () => { answers = Object.assign(blankAnswers(), JSON.parse(JSON.stringify(fn()))); renderDetail(); });
      presets.append(b);
    }
    const areas = [];
    const byArea = new Map();
    for (const q of D.questions) { if (!byArea.has(q.area)) { byArea.set(q.area, []); areas.push(q.area); } byArea.get(q.area).push(q); }
    const groups = areas.map((area) => el("details", {}, [
      el("summary", {}, [area]),
      ...byArea.get(area).map((q) => {
        const sel = el("select", { "aria-label": q.id + " " + q.question }, E_ANSWERS.map((a) => el("option", { value: a }, [a])));
        sel.value = answers[q.id][0];
        sel.addEventListener("change", () => { answers[q.id][0] = sel.value; });
        return el("div", { class: "q" }, [el("div", {}, [el("strong", {}, [q.id + " "]), text(q.question), q.hard_stop ? el("div", { class: "hs" }, ["Hard stop: anything short of yes forces High tier"]) : text("")]), sel]);
      }),
    ]));
    const go = el("button", { type: "button" }, ["Score the vendor"]);
    go.addEventListener("click", () => {
      const form = {};
      for (const q of D.questions) { form["a_" + q.id] = answers[q.id][0]; form["n_" + q.id] = answers[q.id][1]; }
      attempt(() => wb.assess(user, req.id, form), (r) => "Scored: " + r.vendor_risk_pct + "% risk, vendor tier " + r.vendor_tier + ", final tier " + r.final_tier + ".");
    });
    return el("div", {}, [el("h3", {}, [req.state === "assessed" ? "Assess again (reviewers)" : "Assess the vendor (reviewers)"]), presets, ...groups, go]);
  }
  const E_ANSWERS = ["yes", "partial", "no", "unknown", "na"];

  function decideBlock(req) {
    const sel = el("select", { id: "d-decision" }, [["approve", "Approve"], ["conditional", "Approve with conditions"], ["reject", "Reject"]].map(([v, l]) => el("option", { value: v }, [l])));
    const note = el("textarea", { id: "d-note", rows: "2" }, []);
    note.value = "";
    const acc = el("textarea", { id: "d-acc", rows: "2" }, []);
    const go = el("button", { type: "button" }, ["Record the decision"]);
    go.addEventListener("click", () => {
      attempt(() => wb.decide(user, req.id, sel.value, note.value, acc.value), (r) => "Recorded: " + r.state + ". " + (r.review_due ? "Review again by " + r.review_due + "." : ""));
    });
    return el("div", {}, [
      el("h3", {}, ["Decide (reviewers)"]),
      el("label", { for: "d-decision" }, ["Decision"]), sel,
      el("label", { for: "d-note" }, ["Reason (at least 10 characters)"]), note,
      el("label", { for: "d-acc" }, ["Written risk acceptance (needed to approve a High tier request or one with an unmet hard stop; at least 20 characters)"]), acc,
      el("p", {}, [go]),
    ]);
  }

  function renderInventory() {
    const inv = wb.inventory();
    if (!inv.length) { $("inventory").replaceChildren(el("p", { class: "meta" }, ["Nothing approved yet."])); return; }
    $("inventory").replaceChildren(el("table", {}, [
      el("thead", {}, [el("tr", {}, ["Tool", "Vendor", "Tier", "Status", "Review again by"].map((h) => el("th", {}, [h])))]),
      el("tbody", {}, inv.map((r) => el("tr", {}, [el("td", {}, [r.tool_name]), el("td", {}, [r.vendor]), el("td", {}, [tierSpan(r.final_tier)]), el("td", {}, [r.state]), el("td", {}, [r.review_due]) ]))),
    ]));
  }


  // ---- risk acceptances ----------------------------------------------------------------------
  const field = (id, label, node) => [el("label", { for: id }, [label]), node];

  function acceptForm() {
    const linked = wb.requests.filter((r) => r.state === "approved" || r.state === "conditional");
    const link = el("select", { id: "x-request" }, [el("option", { value: "" }, ["No request (a standing exception)"])]
      .concat(linked.map((r) => el("option", { value: String(r.id) }, [r.id + ": " + r.tool_name]))));
    const title = el("input", { id: "x-title", value: "Pilot agent can email any customer" });
    const risk = el("textarea", { id: "x-risk", rows: "2" }, []);
    risk.value = "The pilot agent can send email to any customer address, so a wrong or manipulated draft could go out.";
    const owner = el("input", { id: "x-owner", value: "Pat Owner" });
    const control = el("textarea", { id: "x-control", rows: "2" }, []);
    control.value = "A person reads every draft before it is sent, and the agent has no access to the customer list export.";
    const expires = el("input", { id: "x-expires", value: E.addDays(wb.today(), 90) });
    const go = el("button", { type: "button" }, ["Record the acceptance"]);
    go.addEventListener("click", () => {
      attempt(() => wb.acceptRisk(user, { title: title.value, risk: risk.value, owner: owner.value,
        compensating_control: control.value, expires_on: expires.value, request_id: link.value }),
        (id) => "Risk acceptance " + id + " recorded. You are its approver, and it runs out on " + expires.value.trim() + ".");
    });
    return el("details", {}, [el("summary", {}, ["Record a new risk acceptance"]), el("div", { class: "card" }, [
      ...field("x-title", "Title", title), ...field("x-risk", "The risk being accepted (at least 20 characters)", risk),
      ...field("x-owner", "Owner of the risk (not you)", owner), ...field("x-control", "Compensating control (at least 20 characters)", control),
      ...field("x-expires", "Expires on (YYYY-MM-DD, at most " + 180 + " days out)", expires), ...field("x-request", "Linked approved request (not your own)", link),
      el("p", {}, [go])])]);
  }

  function actionForm(e, kind) {
    const reason = el("input", { id: kind + "-r-" + e.id, placeholder: "Reason, at least 10 characters" });
    const kids = [reason];
    let expires = null;
    if (kind === "renew") {
      expires = el("input", { id: "re-e-" + e.id, value: E.addDays(wb.today(), 90), "aria-label": "New expiry date" });
      kids.unshift(expires);
    }
    const go = el("button", { type: "button" }, [kind === "renew" ? "Renew" : "Close"]);
    go.addEventListener("click", () => {
      if (kind === "renew") attempt(() => wb.renewException(user, e.id, { expires_on: expires.value, reason: reason.value }), () => "Risk acceptance " + e.id + " renewed. You are its approver now.");
      else attempt(() => wb.closeException(user, e.id, { reason: reason.value }), () => "Risk acceptance " + e.id + " closed.");
    });
    return el("details", {}, [el("summary", {}, [kind === "renew" ? "Renew" : "Close"]), el("div", {}, [...kids, go])]);
  }

  function renderExceptions() {
    const rows = wb.exceptions();
    const kids = [];
    if (!wb.isReviewer(user)) {
      $("exceptions").replaceChildren(el("p", { class: "meta" }, ["Only reviewers can see or change risk acceptances. Switch to Riley or Sam."]));
      return;
    }
    kids.push(acceptForm());
    if (!rows.length) kids.push(el("p", { class: "meta" }, ["No risk acceptances yet."]));
    else {
      kids.push(el("table", {}, [
        el("thead", {}, [el("tr", {}, ["#", "Title", "Owner", "Approver", "Tool", "Expires", "Status", ""].map((h) => el("th", {}, [h])))]),
        el("tbody", {}, rows.map((e) => el("tr", {}, [
          el("td", {}, [e.id]), el("td", {}, [e.title]), el("td", {}, [e.owner]), el("td", {}, [nameOf(e.approver)]),
          el("td", {}, [e.tool_name || "none"]),
          el("td", {}, [e.expires_on + (e.status === "closed" ? "" : e.days_left < 0 ? " (" + -e.days_left + " days ago)" : " (" + e.days_left + " days)")]),
          el("td", {}, [el("span", { class: "xs " + e.status.replace(" ", "-") }, [e.status + (e.renewals ? ", renewed " + e.renewals + "x" : "")])]),
          el("td", {}, e.status === "closed" ? [e.close_note ? "Closed: " + e.close_note : ""] : [actionForm(e, "renew"), actionForm(e, "close")]),
        ]))),
      ]));
    }
    $("exceptions").replaceChildren(...kids);
  }

  // ---- indicators and the clock -------------------------------------------------------------------
  async function renderKri() {
    const rows = await wb.kriRows();
    const fmt = (v) => (v === null || v === undefined ? "none" : v instanceof E.PyFloat ? String(v.v) : String(v));
    $("kri").replaceChildren(el("table", {}, [
      el("thead", {}, [el("tr", {}, ["Indicator", "Value", "Status", "What it means"].map((h) => el("th", {}, [h])))]),
      el("tbody", {}, rows.map((r) => el("tr", {}, [el("td", {}, [r.label]), el("td", {}, [fmt(r.value)]),
        el("td", {}, [r.status ? el("span", { class: "xs " + r.status }, [r.status]) : ""]), el("td", { class: "meta" }, [r.note])]))),
    ]));
  }

  function renderClock() {
    $("clock").textContent = "Lab date: " + wb.today() + (offsetDays ? " (" + offsetDays + " days ahead of the real date)" : " (the real date)");
  }
  for (const [id, days] of [["c-30", 30], ["c-90", 90], ["c-180", 180]]) {
    $(id).addEventListener("click", async () => { offsetDays += days; say("The lab clock moved forward " + days + " days. Nothing else changed.", "ok"); await render(); });
  }
  $("c-back").addEventListener("click", async () => { offsetDays = 0; say("The lab clock is back on the real date.", "ok"); await render(); });

  async function renderAudit() {
    const v = await wb.verifyAudit();
    const chain = $("chain");
    chain.textContent = v.ok ? "Chain intact: every entry matches the one before it." : "Chain BROKEN at entry " + v.badId + ": that entry no longer matches its hash.";
    chain.className = "chain " + (v.ok ? "ok" : "broken");
    const rows = wb.audit.slice().reverse();
    $("audit").replaceChildren(el("table", {}, [
      el("thead", {}, [el("tr", {}, ["#", "Time (UTC)", "Who", "What", "Req", "Detail", "Hash"].map((h) => el("th", {}, [h])))]),
      el("tbody", {}, rows.map((r) => el("tr", {}, [
        el("td", {}, [r.id]), el("td", { class: "mono" }, [r.ts.replace("T", " ").replace("Z", "")]), el("td", {}, [nameOf(r.actor)]),
        el("td", {}, [r.action]), el("td", {}, [r.request_id === null ? "" : r.request_id]),
        el("td", { class: "mono" }, [r.detail.length > 120 ? r.detail.slice(0, 120) + "..." : r.detail]),
        el("td", { class: "mono" }, [r.hash.slice(0, 10)]),
      ]))),
    ]));
  }

  async function render() {
    renderRequests();
    renderDetail();
    renderInventory();
    renderExceptions();
    renderClock();
    await renderKri();
    await renderAudit();
    const p = PEOPLE.find((x) => x.email === user);
    $("role-note").textContent = p.role === "reviewer"
      ? "A reviewer can assess vendors and decide requests, but not their own, and a High tier request needs a different reviewer to approve it than the one who assessed it."
      : "A requester can ask for a tool and follow it. Try opening a request here and assessing it anyway.";
  }

  // ---- tampering, to show the chain break ------------------------------------------------------------
  $("t-edit").addEventListener("click", async () => {
    if (wb.audit.length < 2) return;
    wb.audit[1].actor = "someone.else@example.test";
    say("Entry 2 now says someone else did it. The page did not touch any hash.", "denied");
    await renderAudit();
  });
  $("t-remove").addEventListener("click", async () => {
    if (wb.audit.length < 3) return;
    wb.audit.splice(1, 1);
    say("Entry 2 was removed from the middle of the log.", "denied");
    await renderAudit();
  });

  // ---- start --------------------------------------------------------------------------------------------
  for (const p of PEOPLE) $("who").append(el("option", { value: p.email }, [p.name + " (" + p.role + ")"]));
  user = PEOPLE[0].email;
  $("who").value = user;
  $("who").addEventListener("change", async (e) => { user = e.target.value; say("", null); await render(); });
  $("reset").addEventListener("click", reset);
  buildIntake();
  reset();
})();
