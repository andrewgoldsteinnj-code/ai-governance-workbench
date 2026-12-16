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

    inventory() {
      return this.requests
        .filter((r) => r.state === "approved" || r.state === "conditional")
        .sort((a, b) => (a.review_due < b.review_due ? -1 : a.review_due > b.review_due ? 1 : a.id - b.id));
    }
  }

  async function rowHash(prev, ts, actor, action, requestId, detail) {
    return sha256(prev + pyJson([ts, actor, action, requestId, detail], { compact: true }));
  }

  const api = { Workbench, PolicyError, PyFloat, pyJson, pyRound1, addMonths, score, makeRisk, rowHash };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  globalThis.WorkbenchEngine = api;
})();
