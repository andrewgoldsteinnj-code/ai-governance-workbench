// A JavaScript port of the workbench's rules: workbench/risk.py, the scorer in vendor_risk.py,
// the request flow in core.py (submit, assess, decide) and the hash-chained audit log in store.py.
// Everything is held in memory. There is no storage, no network and no sign-in.
// tests/test_web_parity.py runs this file and the Python on the same scripted sessions and
// fails if requests, refusals or audit hashes differ.
(function () {
  "use strict";

  const OPEN_STATES = ["submitted", "assessed"];
  const DECISIONS = { approve: "approved", conditional: "conditional", reject: "rejected" };
  const ANSWERS = ["yes", "partial", "no", "unknown", "na"];
  const POINTS = { yes: 0, partial: 1, no: 2, unknown: 2 };
  const MAX_EXCEPTION_DAYS = 180, EXCEPTION_SOON_DAYS = 30, REPEAT_RENEWALS = 2, DECISION_TARGET_DAYS = 10;
  const STALE_OPEN_DAYS = 14, REVIEW_SOON_DAYS = 30, STALE_RED_COUNT = 3;
  const MAX_LEN = { tool_name: 100, vendor: 100, use_case: 1000, note: 1000, answer_note: 300 };

  class PolicyError extends Error {
    constructor(message, status) { super(message); this.status = status || 400; }
  }

  // ---- Python-compatible helpers ---------------------------------------------
  class PyFloat { constructor(v) { this.v = v; } }

  function cpLen(s) { return Array.from(s).length; }
  function words(s) { return String(s).split(/\s+/).filter(Boolean); }
  function squash(s) { return words(s).join(" "); }

  // json.dumps(ensure_ascii=True), with optional sorted keys and compact separators.
  function pyJson(value, opts) {
    const sortKeys = Boolean(opts && opts.sortKeys);
    const sep = opts && opts.compact ? [",", ":"] : [", ", ": "];
    function str(s) {
      let out = '"';
      for (let i = 0; i < s.length; i++) {
        const c = s.charCodeAt(i);
        const ch = s[i];
        if (ch === '"') out += '\\"';
        else if (ch === "\\") out += "\\\\";
        else if (ch === "\n") out += "\\n";
        else if (ch === "\r") out += "\\r";
        else if (ch === "\t") out += "\\t";
        else if (ch === "\b") out += "\\b";
        else if (ch === "\f") out += "\\f";
        else if (c < 0x20 || c > 0x7e) out += "\\u" + c.toString(16).padStart(4, "0");
        else out += ch;
      }
      return out + '"';
    }
    function enc(v) {
      if (v === null || v === undefined) return "null";
      if (v === true) return "true";
      if (v === false) return "false";
      if (v instanceof PyFloat) return Number.isInteger(v.v) ? v.v.toFixed(1) : String(v.v);
      if (typeof v === "number") return String(v);
      if (typeof v === "string") return str(v);
      if (Array.isArray(v)) return "[" + v.map(enc).join(sep[0]) + "]";
      let keys = Object.keys(v);
      if (sortKeys) keys = keys.sort();
      return "{" + keys.map((k) => str(k) + sep[1] + enc(v[k])).join(sep[0]) + "}";
    }
    return enc(value);
  }

  // round(x, 1) the way Python does it: half to even on an exact tie.
  function pyRound1(x) {
    const q = x * 4;
    if (Number.isInteger(q) && q % 2 !== 0) {
      const lo = Math.floor(x * 10);
      return (lo % 2 === 0 ? lo : lo + 1) / 10;
    }
    return Number(x.toFixed(1));
  }

  async function sha256(text) {
    const buf = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
  }

  // ---- dates ---------------------------------------------------------------------
  function daysInMonth(y, m) { return new Date(Date.UTC(y, m, 0)).getUTCDate(); } // m is 1 to 12
  function addMonths(iso, months) {
    let [y, m, d] = iso.split("-").map(Number);
    const month = m - 1 + months;
    y += Math.floor(month / 12);
    m = (month % 12) + 1;
    d = Math.min(d, daysInMonth(y, m));
    return String(y).padStart(4, "0") + "-" + String(m).padStart(2, "0") + "-" + String(d).padStart(2, "0");
  }
  // Dates as "YYYY-MM-DD" strings. Day numbers count whole days since 1970-01-01.
  function dayNumber(iso) { const [y, m, d] = iso.split("-").map(Number); return Math.round(Date.UTC(y, m - 1, d) / 86400000); }
  function addDays(iso, days) { return new Date((dayNumber(iso) + days) * 86400000).toISOString().slice(0, 10); }
  // Only YYYY-MM-DD, and only a real calendar day. Returns the ISO string or null.
  function parseIsoDate(raw) {
    if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(raw)) return null;
    const [y, m, d] = raw.split("-").map(Number);
    if (y < 1 || m < 1 || m > 12 || d < 1 || d > daysInMonth(y, m)) return null;
    return raw;
  }
  function isoSeconds(date) { return date.toISOString().slice(0, 19) + "Z"; }

  // ---- risk ------------------------------------------------------------------------
  function makeRisk(D) {
    const TIERS = ["Low", "Medium", "High"];
    return {
      inherentTier(dataClasses, autonomy, scope) {
        const data = Math.max(0, ...dataClasses.map((c) => D.data_classes[c]));
        const points = Math.max(data, D.autonomy[autonomy]) + D.scope[scope];
        if (points <= 1) return "Low";
        return points === 2 ? "Medium" : "High";
      },
      combine(inherent, vendor) {
        if (vendor === null || vendor === undefined) return inherent;
        return TIERS[Math.max(TIERS.indexOf(inherent), TIERS.indexOf(vendor))];
      },
    };
  }

  function score(questions, answers) {
    let got = 0, maxi = 0;
    const hardStops = [], gaps = [];
    const byArea = {};
    for (const q of questions) {
      const [ans, note] = answers[q.id] || ["unknown", "No answer given"];
      if (ans === "na") continue;
      const pts = POINTS[ans];
      got += pts * q.weight;
      maxi += 2 * q.weight;
      const area = byArea[q.area] || (byArea[q.area] = [0, 0]);
      area[0] += pts * q.weight;
      area[1] += 2 * q.weight;
      if (pts) gaps.push({ q, ans, note });
      if (q.hard_stop && ans !== "yes") hardStops.push({ q, ans, note });
    }
    const riskPct = maxi ? pyRound1((100 * got) / maxi) : 0.0;
    let tier = riskPct < 20 ? "Low" : riskPct < 40 ? "Medium" : "High";
    if (hardStops.length) tier = "High";
    gaps.sort((a, b) => (b.q.weight * POINTS[b.ans] - a.q.weight * POINTS[a.ans]) || (a.q.id < b.q.id ? -1 : a.q.id > b.q.id ? 1 : 0));
    const byAreaPct = {};
    for (const [a, v] of Object.entries(byArea)) byAreaPct[a] = pyRound1((100 * v[0]) / v[1]);
    return { riskPct, tier, hardStops, gaps, byAreaPct };
  }

  // ---- the workbench -----------------------------------------------------------------
  class Workbench {
    // clock() returns a Date. reviewers is a list of lowercase addresses.
    constructor(D, reviewers, options) {
      this.D = D;
      this.risk = makeRisk(D);
      this.questions = D.questions;
      this.reviewers = new Set(reviewers.map((r) => r.trim().toLowerCase()).filter(Boolean));
      this.secondReviewerForHigh = !options || options.secondReviewerForHigh !== false;
      this.clock = (options && options.clock) || (() => new Date());
      this.requests = [];
      this.audit = [];
      this.exceptionRows = [];
    }

    now() { return isoSeconds(this.clock()); }
    isReviewer(user) { return this.reviewers.has(user); }

    async _audit(actor, action, requestId, detail) {
      const prev = this.audit.length ? this.audit[this.audit.length - 1].hash : this.D.genesis;
      const ts = this.now();
      const detailJson = pyJson(detail, { sortKeys: true, compact: true });
      const hash = await rowHash(prev, ts, actor, action, requestId, detailJson);
      this.audit.push({ id: this.audit.length + 1, ts, actor, action, request_id: requestId, detail: detailJson, prev_hash: prev, hash });
    }

    async verifyAudit() {
      let prev = this.D.genesis;
      for (const r of this.audit) {
        const expected = await rowHash(prev, r.ts, r.actor, r.action, r.request_id, r.detail);
        if (r.prev_hash !== prev || r.hash !== expected) return { ok: false, badId: r.id };
        prev = r.hash;
      }
      return { ok: true, badId: null };
    }

    async recordEvent(actor, action, requestId, detail) { await this._audit(actor, action, requestId, detail); }

    getRequest(rid) { return this.requests.find((r) => r.id === rid) || null; }

    cleanIntake(form) {
      const text = (key, label, minimum) => {
        minimum = minimum === undefined ? 1 : minimum;
        const raw = form[key] === undefined || form[key] === null ? "" : String(form[key]);
        const value = key !== "use_case" ? squash(raw) : raw.trim();
        if (cpLen(value) < minimum) throw new PolicyError(label + " is required.");
        if (cpLen(value) > MAX_LEN[key]) throw new PolicyError(label + " is too long (limit " + MAX_LEN[key] + " characters).");
        for (const ch of value) {
          if (ch.codePointAt(0) < 32 && !"\n\r\t".includes(ch)) throw new PolicyError(label + " contains characters that aren't allowed.");
        }
        return value;
      };
      let classes = form.data_classes === undefined ? [] : form.data_classes;
      if (typeof classes === "string") classes = [classes];
      if (!classes.length) throw new PolicyError("Choose at least one kind of data.");
      if (classes.some((c) => !(c in this.D.data_classes))) throw new PolicyError("Unknown data type.");
      if (!(form.autonomy in this.D.autonomy)) throw new PolicyError("Choose what the tool can do.");
      if (!(form.scope in this.D.scope)) throw new PolicyError("Choose who will use it.");
      const order = Object.keys(this.D.data_classes);
      const unique = Array.from(new Set(classes)).sort((a, b) => order.indexOf(a) - order.indexOf(b));
      return {
        tool_name: text("tool_name", "Tool name"),
        vendor: text("vendor", "Vendor"),
        use_case: text("use_case", "Use case", 10),
        data_classes: unique,
        autonomy: form.autonomy,
        scope: form.scope,
      };
    }

    async submit(user, form, demo) {
      const f = this.cleanIntake(form);
      const tier = this.risk.inherentTier(f.data_classes, f.autonomy, f.scope);
      const rid = this.requests.length + 1;
      this.requests.push({
        id: rid, created_at: this.now(), requester: user, tool_name: f.tool_name, vendor: f.vendor,
        use_case: f.use_case, data_classes: f.data_classes, autonomy: f.autonomy, scope: f.scope,
        inherent_tier: tier, state: "submitted", final_tier: tier, answers: {}, hard_stops: [],
        vendor_risk_pct: null, vendor_tier: null, assessed_by: null, decision_by: null,
        decision_note: null, risk_acceptance: null, review_due: null, demo: Boolean(demo),
      });
      await this._audit(user, "request.submitted", rid, { tool: f.tool_name, vendor: f.vendor, inherent_tier: tier });
      return rid;
    }

    async _requireReviewer(user, rid, action) {
      const req = this.getRequest(rid);
      if (!req) throw new PolicyError("Request not found.", 404);
      if (!this.isReviewer(user)) {
        await this.recordEvent(user, "denied.not_reviewer", rid, { attempted: action });
        throw new PolicyError("Only reviewers can do that.", 403);
      }
      if (req.requester === user) {
        await this.recordEvent(user, "denied.own_request", rid, { attempted: action });
        throw new PolicyError("You can't review your own request.", 403);
      }
      if (!OPEN_STATES.includes(req.state)) throw new PolicyError("This request already has a decision.");
      return req;
    }

    // answers: { questionId: [answer, note] }. Returns the cleaned map.
    cleanAnswers(form) {
      const answers = {};
      for (const q of this.questions) {
        const raw = form["a_" + q.id];
        const answer = raw === undefined || raw === null ? "" : String(raw).trim().toLowerCase();
        if (!ANSWERS.includes(answer)) throw new PolicyError("Answer question " + q.id + ".");
        const rawNote = form["n_" + q.id];
        const note = squash(rawNote === undefined || rawNote === null ? "" : rawNote);
        if (cpLen(note) > MAX_LEN.answer_note) throw new PolicyError("The note on question " + q.id + " is too long.");
        answers[q.id] = [answer, note];
      }
      return answers;
    }

    async assess(user, rid, form) {
      const req = await this._requireReviewer(user, rid, "assess");
      const answers = this.cleanAnswers(form);
      const result = score(this.questions, answers);
      const final = this.risk.combine(req.inherent_tier, result.tier);
      const hardIds = result.hardStops.map((h) => h.q.id);
      Object.assign(req, {
        answers, vendor_risk_pct: result.riskPct, vendor_tier: result.tier, hard_stops: hardIds,
        final_tier: final, state: "assessed", assessed_by: user, assessed_at: this.now(),
      });
      await this._audit(user, "request.assessed", rid, {
        vendor_risk_pct: new PyFloat(result.riskPct), vendor_tier: result.tier, hard_stops: hardIds, final_tier: final,
      });
      return req;
    }

    async decide(user, rid, decision, note, riskAcceptance) {
      const req = await this._requireReviewer(user, rid, "decide");
      if (!(decision in DECISIONS)) throw new PolicyError("Choose approve, approve with conditions, or reject.");
      if (req.state !== "assessed") throw new PolicyError("Complete the vendor assessment before deciding.");
      note = squash(note === undefined || note === null ? "" : note);
      riskAcceptance = squash(riskAcceptance === undefined || riskAcceptance === null ? "" : riskAcceptance);
      if (cpLen(note) < 10) throw new PolicyError("Write a reason of at least 10 characters.");
      if (cpLen(note) > MAX_LEN.note || cpLen(riskAcceptance) > MAX_LEN.note) throw new PolicyError("The text is too long.");
      const state = DECISIONS[decision];
      const needsAcceptance = req.final_tier === "High" || req.hard_stops.length > 0;
      if (state !== "rejected") {
        if (needsAcceptance && cpLen(riskAcceptance) < 20) {
          throw new PolicyError(
            "This request is High tier or has a hard stop that isn't fully met. " +
            "Approving needs a written risk acceptance (at least 20 characters)."
          );
        }
        if (this.secondReviewerForHigh && req.final_tier === "High" && req.assessed_by === user) {
          await this.recordEvent(user, "denied.same_reviewer", rid, { attempted: "decide" });
          throw new PolicyError("A High tier request needs a different reviewer to approve it than the one who assessed it.", 403);
        }
      }
      let due = null;
      if (state !== "rejected") due = addMonths(this.now().slice(0, 10), this.D.review_months[req.final_tier]);
      const acceptance = state !== "rejected" ? riskAcceptance : "";
      Object.assign(req, {
        state, decision_by: user, decision_at: this.now(), decision_note: note,
        risk_acceptance: acceptance || null, review_due: due,
      });
      await this._audit(user, "request." + state, rid, { note, risk_acceptance: Boolean(acceptance), review_due: due });
      return req;
    }

    // ---- risk acceptances (exceptions), a port of the same names in core.py ----------------------
    _text(form, key, label, minimum, maximum) {
      maximum = maximum === undefined ? 1000 : maximum;
      const raw = form[key] === undefined || form[key] === null ? "" : String(form[key]);
      const value = squash(raw);
      if (cpLen(value) < minimum) throw new PolicyError(label + " is required" + (minimum > 1 ? " (at least " + minimum + " characters)." : "."));
      if (cpLen(value) > maximum) throw new PolicyError(label + " is too long (limit " + maximum + " characters).");
      for (const ch of value) if (ch.codePointAt(0) < 32) throw new PolicyError(label + " contains characters that aren't allowed.");
      return value;
    }

    today() { return this.now().slice(0, 10); }

    _futureDate(raw, label) {
      const text = String(raw === undefined || raw === null ? "" : raw).trim();
      const iso = parseIsoDate(text);
      if (iso === null) throw new PolicyError(label + " must be a date like 2027-03-01.");
      const today = this.today();
      if (dayNumber(iso) <= dayNumber(today)) throw new PolicyError(label + " must be after today.");
      if (dayNumber(iso) > dayNumber(today) + MAX_EXCEPTION_DAYS) {
        throw new PolicyError(label + " can be at most " + MAX_EXCEPTION_DAYS + " days from today. Renew it later if it is still needed.");
      }
      return iso;
    }

    async _requireReviewerForException(user, eid, action) {
      if (!this.isReviewer(user)) {
        await this.recordEvent(user, "denied.not_reviewer", null, { attempted: action });
        throw new PolicyError("Only reviewers can do that.", 403);
      }
      if (eid === null) return null;
      const row = this.exceptionRows.find((e) => e.id === eid);
      if (!row) throw new PolicyError("Risk acceptance not found.", 404);
      return row;
    }

    async _notTheOwner(user, owner, action) {
      if (owner.toLowerCase() === user) {
        await this.recordEvent(user, "denied.own_acceptance", null, { attempted: action });
        throw new PolicyError("The owner of the risk can't also be the person who accepts it.", 403);
      }
    }

    exceptionStatus(e) {
      if (e.status === "closed") return "closed";
      const today = dayNumber(this.today()), end = dayNumber(e.expires_on);
      if (end < today) return "reopened";
      return end <= today + EXCEPTION_SOON_DAYS ? "expiring" : "in force";
    }

    exceptions() {
      const today = dayNumber(this.today());
      const names = new Map(this.requests.map((r) => [r.id, r.tool_name]));
      const order = { reopened: 0, expiring: 1, "in force": 2, closed: 3 };
      return this.exceptionRows
        .map((e) => ({ ...e, status: this.exceptionStatus(e), days_left: dayNumber(e.expires_on) - today,
          tool_name: e.request_id === null ? null : (names.get(e.request_id) || null) }))
        .sort((a, b) => (order[a.status] - order[b.status]) || (a.expires_on < b.expires_on ? -1 : a.expires_on > b.expires_on ? 1 : 0) || (a.id - b.id));
    }

    async acceptRisk(user, form) {
      await this._requireReviewerForException(user, null, "accept_risk");
      const owner = this._text(form, "owner", "Owner", 3, 100);
      const ridRaw = String(form.request_id === undefined || form.request_id === null ? "" : form.request_id).trim();
      let rid = null;
      if (ridRaw) {
        if (!/^[0-9]+$/.test(ridRaw) || ridRaw.length > 9) throw new PolicyError("The linked request must be a request number.");
        const req = this.getRequest(parseInt(ridRaw, 10));
        if (!req) throw new PolicyError("The linked request was not found.");
        if (req.state !== "approved" && req.state !== "conditional") throw new PolicyError("A risk acceptance links to an approved tool, or to no request at all.");
        rid = req.id;
        if (req.requester === user) {
          await this.recordEvent(user, "denied.own_request", rid, { attempted: "accept_risk" });
          throw new PolicyError("You can't accept a risk on your own request.", 403);
        }
      }
      const clean = {
        title: this._text(form, "title", "Title", 5, 100),
        risk: this._text(form, "risk", "The risk", 20),
        owner,
        compensating_control: this._text(form, "compensating_control", "Compensating control", 20),
        expires_on: this._futureDate(form.expires_on, "Expiry date"),
        request_id: rid,
      };
      await this._notTheOwner(user, owner, "accept_risk");
      const id = this.exceptionRows.length + 1;
      const now = this.now();
      this.exceptionRows.push({ id, created_at: now, ...clean, approver: user, status: "open", renewals: 0,
        renewal_reason: null, updated_at: now, closed_by: null, closed_at: null, close_note: null });
      await this._audit(user, "exception.accepted", rid, { exception_id: id, owner, expires_on: clean.expires_on });
      return id;
    }

    async renewException(user, eid, form) {
      const e = await this._requireReviewerForException(user, eid, "renew_exception");
      if (e.status === "closed") throw new PolicyError("A closed risk acceptance can't be renewed. Record a new one.");
      await this._notTheOwner(user, e.owner, "renew_exception");
      const reason = this._text(form, "reason", "Reason for renewing", 10, 500);
      const expires = this._futureDate(form.expires_on, "New expiry date");
      const old = { expires_on: e.expires_on, approver: e.approver };
      Object.assign(e, { expires_on: expires, approver: user, renewals: e.renewals + 1, renewal_reason: reason, updated_at: this.now() });
      await this._audit(user, "exception.renewed", e.request_id,
        { exception_id: e.id, from_expiry: old.expires_on, to_expiry: expires, previous_approver: old.approver });
    }

    async closeException(user, eid, form) {
      const e = await this._requireReviewerForException(user, eid, "close_exception");
      if (e.status === "closed") throw new PolicyError("This risk acceptance is already closed.");
      const reason = this._text(form, "reason", "Reason for closing", 10, 500);
      const now = this.now();
      Object.assign(e, { status: "closed", closed_by: user, closed_at: now, close_note: reason, updated_at: now });
      await this._audit(user, "exception.closed", e.request_id, { exception_id: e.id });
    }

    // ---- key risk indicators: the rows that need only requests, the audit log and acceptances ----
    decisionDays() {
      const start = new Map(), end = new Map();
      for (const r of this.audit) {
        if (r.request_id === null) continue;
        if (r.action === "request.submitted") { if (!start.has(r.request_id)) start.set(r.request_id, r.ts); }
        else if (["request.approved", "request.conditional", "request.rejected"].includes(r.action)) { if (!end.has(r.request_id)) end.set(r.request_id, r.ts); }
      }
      const out = [];
      for (const [id, ts] of end) if (start.has(id)) out.push((Date.parse(ts) - Date.parse(start.get(id))) / 1000 / 86400);
      return out;
    }

    async kriRows() {
      const today = dayNumber(this.today());
      const rows = this.requests.slice().reverse();
      const inventory = rows.filter((r) => r.state === "approved" || r.state === "conditional");
      const openAges = rows.filter((r) => OPEN_STATES.includes(r.state)).map((r) => today - dayNumber(r.created_at.slice(0, 10)));
      const due = inventory.map((r) => dayNumber(r.review_due));
      const st = Object.fromEntries(["submitted", "assessed", "approved", "conditional", "rejected"].map((s) => [s, rows.filter((r) => r.state === s).length]));
      const tiers = Object.fromEntries(["Low", "Medium", "High"].map((t) => [t, inventory.filter((r) => r.final_tier === t).length]));
      const days = this.decisionDays().sort((a, b) => a - b);
      const mid = Math.floor(days.length / 2);
      const median = !days.length ? null : pyRound1(days.length % 2 ? days[mid] : (days[mid - 1] + days[mid]) / 2);
      const slow = days.filter((d) => d > DECISION_TARGET_DAYS).length;
      const clean = inventory.filter((r) => !r.hard_stops.length && !r.risk_acceptance).length;
      const ex = this.exceptions();
      const exOpen = ex.filter((e) => e.status === "in force" || e.status === "expiring").length;
      const exExpiring = ex.filter((e) => e.status === "expiring").length;
      const exReopened = ex.filter((e) => e.status === "reopened").length;
      const exRepeat = ex.filter((e) => e.status !== "closed" && e.renewals >= REPEAT_RENEWALS).length;
      const stale = openAges.filter((a) => a > STALE_OPEN_DAYS).length;
      const overdue = due.filter((d) => d < today).length;
      const dueSoon = due.filter((d) => today <= d && d <= today + REVIEW_SOON_DAYS).length;
      const denied = this.audit.filter((r) => r.action.startsWith("denied.")).length;
      const chain = (await this.verifyAudit()).ok;
      const level = (red, amber) => (red ? "red" : amber ? "amber" : "green");
      const row = (label, value, status, note) => ({ label, value, status, note });
      return [
        row("Requests, all time", rows.length, null, "Every request ever submitted."),
        row("Open requests", openAges.length, null, "Submitted or assessed, no decision yet. Stale means older than " + STALE_OPEN_DAYS + " days."),
        row("Median days from request to decision", median, null, "From the audit log, over " + days.length + " decided request(s). None means no decision yet."),
        row("Decisions that took more than " + DECISION_TARGET_DAYS + " days", slow, level(slow >= STALE_RED_COUNT, slow > 0), "Reviewers may be the bottleneck. The 10 day target is a judgment call."),
        row("Approvals with no hard stop and no risk acceptance", inventory.length ? clean + " of " + inventory.length : null, null,
          "Tools that cleared every check with nothing waived. A proxy for how much of review could be routine."),
        row("Stale open requests", stale, level(stale >= STALE_RED_COUNT, stale > 0), "People are waiting on a reviewer."),
        row("Oldest open request (days)", openAges.length ? Math.max(...openAges) : null, null, "Age of the longest wait."),
        row("Tools in the inventory", st.approved + st.conditional, null, "Low " + tiers.Low + ", Medium " + tiers.Medium + ", High " + tiers.High + "."),
        row("Approved with conditions", st.conditional, null, "Conditions are in each decision note."),
        row("Reviews overdue", overdue, level(overdue > 0, false), "Review date has passed."),
        row("Reviews due in " + REVIEW_SOON_DAYS + " days", dueSoon, level(false, dueSoon > 0), "Plan these now."),
        row("Approved on a written risk acceptance", inventory.filter((r) => r.risk_acceptance).length, null, "A person accepted the risk."),
        row("Approved with an unmet hard stop", inventory.filter((r) => r.hard_stops.length).length, null, "Subset of the above, forced to High."),
        row("Rejected", st.rejected, null, "Requests turned down."),
        row("Risk acceptances in force", exOpen, null, "Written acceptances with an owner, an approver, a compensating control and an expiry date."),
        row("Risk acceptances expiring in " + EXCEPTION_SOON_DAYS + " days", exExpiring, level(false, exExpiring > 0), "Renew or close these before the date."),
        row("Risk acceptances expired and not renewed", exReopened, level(exReopened > 0, false), "The date has passed, so the risk is open again until someone renews or closes it."),
        row("Risk acceptances renewed " + REPEAT_RENEWALS + " or more times", exRepeat, level(false, exRepeat > 0), "Repeated renewal can turn a temporary exception into a permanent one."),
        row("Denied attempts in the audit log", denied, level(false, denied > 0), "Someone tried an action the rules forbid."),
        row("Audit chain", chain ? "intact" : "BROKEN", level(!chain, false), "Each log entry still matches the one before it."),
      ];
    }

    inventory() {
      return this.requests
        .filter((r) => r.state === "approved" || r.state === "conditional")
        .sort((a, b) => (a.review_due < b.review_due ? -1 : a.review_due > b.review_due ? 1 : a.id - b.id));
    }
  }

  async function rowHash(prev, ts, actor, action, requestId, detail) {
    return sha256(prev + pyJson([ts, actor, action, requestId, detail], { compact: true }));
  }

  const api = { Workbench, PolicyError, PyFloat, pyJson, pyRound1, addMonths, addDays, dayNumber, score, makeRisk, rowHash };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  globalThis.WorkbenchEngine = api;
})();
