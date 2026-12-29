// Usage: node web/parity-check.js golden.json
// golden.json is written by tests/test_web_parity.py from the real Python code.
// Prints one line per mismatch and exits 1 if there is any.
"use strict";
const fs = require("fs");
const path = require("path");
require(path.join(__dirname, "data.js"));
const E = require(path.join(__dirname, "engine.js"));

const D = globalThis.WORKBENCH_DATA;
const golden = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const bad = [];
let checks = 0;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const sortDeep = (v) => (Array.isArray(v) ? v.map(sortDeep) : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, sortDeep(v[k])])) : v);
const norm = (v) => JSON.stringify(sortDeep(v));

const REQUEST_FIELDS = ["id", "created_at", "requester", "tool_name", "vendor", "use_case", "data_classes", "autonomy", "scope",
  "inherent_tier", "state", "final_tier", "answers", "vendor_risk_pct", "vendor_tier", "hard_stops", "assessed_by",
  "decision_by", "decision_note", "risk_acceptance", "review_due"];
const EXCEPTION_FIELDS = ["id", "request_id", "title", "risk", "owner", "approver", "compensating_control", "expires_on",
  "status", "renewals", "closed_by", "close_note", "days_left", "tool_name"];
const AUDIT_FIELDS = ["id", "ts", "actor", "action", "request_id", "detail", "prev_hash", "hash"];

async function main() {
  const risk = E.makeRisk(D);
  for (const c of golden.json) {
    checks++;
    const got = E.pyJson(c.value, { sortKeys: c.sort, compact: c.compact });
    if (got !== c.expect) bad.push(`json ${JSON.stringify(c.value).slice(0, 60)}: js ${got} py ${c.expect}`);
  }
  for (const c of golden.tiers) {
    checks++;
    const got = [risk.inherentTier(c.data, c.autonomy, c.scope), risk.combine(c.inherent, c.vendor)];
    if (!same(got, c.expect)) bad.push(`tier ${JSON.stringify(c)}: js ${got} py ${c.expect}`);
  }
  for (const c of golden.scores) {
    checks++;
    const r = E.score(D.questions, c.answers);
    const got = { risk_pct: r.riskPct, tier: r.tier, hard_stops: r.hardStops.map((h) => h.q.id), gaps: r.gaps.map((g) => g.q.id), by_area: r.byAreaPct };
    if (norm(got) !== norm(c.expect)) bad.push(`score ${c.label}: js ${norm(got).slice(0, 200)} py ${norm(c.expect).slice(0, 200)}`);
  }
  for (const [n, s] of golden.scenarios.entries()) {
    let now = new Date(s.steps[0].at);
    const wb = new E.Workbench(D, s.reviewers, { secondReviewerForHigh: s.second, clock: () => now });
    const results = [];
    for (const step of s.steps) {
      now = new Date(step.at);
      try {
        if (step.op === "submit") await wb.submit(step.user, step.form);
        else if (step.op === "assess") await wb.assess(step.user, step.rid, step.form);
        else if (step.op === "accept") await wb.acceptRisk(step.user, step.form);
        else if (step.op === "renew") await wb.renewException(step.user, step.eid, step.form);
        else if (step.op === "close") await wb.closeException(step.user, step.eid, step.form);
        else await wb.decide(step.user, step.rid, step.decision, step.note, step.risk_acceptance);
        results.push({ ok: true });
      } catch (e) {
        if (!(e instanceof E.PolicyError)) throw e;
        results.push({ error: e.message, status: e.status });
      }
    }
    checks++;
    if (!same(results, s.results)) {
      const i = results.findIndex((r, k) => !same(r, s.results[k]));
      bad.push(`scenario ${n} step ${i} (${s.steps[i].op}): js ${JSON.stringify(results[i])} py ${JSON.stringify(s.results[i])}`);
      continue;
    }
    const reqs = wb.requests.map((r) => Object.fromEntries(REQUEST_FIELDS.map((f) => [f, r[f]])));
    checks++;
    if (norm(reqs) !== norm(s.requests)) bad.push(`scenario ${n}: requests differ`);
    const audit = wb.audit.map((r) => Object.fromEntries(AUDIT_FIELDS.map((f) => [f, r[f]])));
    checks++;
    if (norm(audit) !== norm(s.audit)) {
      const i = audit.findIndex((r, k) => norm(r) !== norm(s.audit[k]));
      bad.push(`scenario ${n}: audit row ${i} differs: js ${norm(audit[i])} py ${norm(s.audit[i])}`);
    }
    // Key risk indicators and the register at later dates, so acceptances expire and reopen.
    const pyNotInLab = new Set(golden.not_in_lab);
    for (const snap of s.snapshots) {
      now = new Date(snap.now);
      const rows = await wb.kriRows();
      const pyByLabel = new Map(snap.kri.map((r) => [r.label, r]));
      checks++;
      const missing = snap.kri.filter((r) => !pyNotInLab.has(r.label) && !rows.some((j) => j.label === r.label));
      if (missing.length || rows.some((j) => !pyByLabel.has(j.label))) bad.push(`scenario ${n} at ${snap.now}: the lab and the app show different indicators`);
      for (const j of rows) {
        const p = pyByLabel.get(j.label);
        if (!p) continue;
        checks++;
        if (norm({ v: j.value, s: j.status, n: j.note }) !== norm({ v: p.value, s: p.status, n: p.note })) {
          bad.push(`scenario ${n} at ${snap.now}: indicator "${j.label}": js ${JSON.stringify([j.value, j.status, j.note])} py ${JSON.stringify([p.value, p.status, p.note])}`);
        }
      }
      const ex = wb.exceptions().map((e) => Object.fromEntries(EXCEPTION_FIELDS.map((f) => [f, e[f]])));
      checks++;
      if (norm(ex) !== norm(snap.exceptions)) bad.push(`scenario ${n} at ${snap.now}: the register differs: js ${norm(ex).slice(0, 300)} py ${norm(snap.exceptions).slice(0, 300)}`);
    }
    checks++;
    const v = await wb.verifyAudit();
    if (!v.ok) bad.push(`scenario ${n}: a fresh chain does not verify`);
    for (const t of s.tampers) {
      const copy = wb.audit.map((r) => ({ ...r }));
      const row = copy.find((r) => r.id === t.id);
      row[t.field] = t.value;
      const saved = wb.audit;
      wb.audit = copy;
      const got = await wb.verifyAudit();
      wb.audit = saved;
      checks++;
      if (got.ok !== t.ok || got.badId !== t.bad_id) bad.push(`scenario ${n}: tamper ${t.field} row ${t.id}: js ${JSON.stringify(got)} py ${t.ok}/${t.bad_id}`);
    }
  }
  if (bad.length) {
    console.log(bad.slice(0, 20).join("\n"));
    console.log(`${bad.length} of ${checks} checks differ`);
    process.exit(1);
  }
  console.log(`${checks} checks match`);
}
main().catch((e) => { console.log(e.stack); process.exit(2); });
