// Records the walkthrough video and the replay screenshots from the real app running locally.
// Needs: python3, node, ffmpeg, and the `playwright` node package with Chromium installed
// (not a dependency of the app; nothing here is installed by the repo).
// Run from the repo root:  node demo/build/record.mjs
import { spawn, execFileSync } from "node:child_process";
import { readFileSync, writeFileSync, mkdirSync, rmSync, readdirSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const ROOT = process.cwd();
const DEMO = path.join(ROOT, "demo");
const SHOTS = path.join(DEMO, "shots");
const TMP = "/tmp/wb-demo-record";
const spec = JSON.parse(readFileSync(path.join(DEMO, "build", "steps.json"), "utf8"));
const STEP = Object.fromEntries(spec.steps.map((s) => [s.id, s]));
const PORT = 8765, BASE = `http://127.0.0.1:${PORT}`;
const PRIYA = "priya.requester@example.test", REV_A = "reviewer.a@example.test", REV_B = "reviewer.b@example.test";

rmSync(TMP, { recursive: true, force: true });
mkdirSync(TMP, { recursive: true }); mkdirSync(SHOTS, { recursive: true });

const server = spawn("python3", ["-m", "workbench"], {
  cwd: ROOT, stdio: ["ignore", "ignore", "inherit"],
  env: { ...process.env, PORT: String(PORT), WORKBENCH_DB: path.join(TMP, "wb.db"),
         WORKBENCH_REVIEWERS: `${REV_A},${REV_B}`, WORKBENCH_SEED_DEMO: "1" },
});
for (let i = 0; i < 50; i++) {
  try { if ((await fetch(`${BASE}/healthz`)).ok) break; } catch {}
  await new Promise((r) => setTimeout(r, 200));
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
// Narration timing. If build/audio/<id>.wav exists (made by build/narrate.py) its length sets how long the scene lasts;
// otherwise the length is estimated from the word count so the captions-only version still reads at a natural pace.
const AUDIO = path.join(DEMO, "build", "audio");
const audioMs = (id) => {
  const f = path.join(AUDIO, `${id}.wav`);
  if (existsSync(f)) return Math.round(parseFloat(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f]).toString()) * 1000);
  return Math.round((STEP[id].narration.split(/\s+/).length / 2.5) * 1000);
};
const starts = {}, ends = {};
let t0 = 0;
const begin = (id) => { starts[id] = Date.now() - t0; };
// Hold the scene until the narration has finished (plus a short pause), and at least minMs after it began.
const end = async (id, minMs = 0) => {
  const want = Math.max(minMs, audioMs(id) + 900);
  const left = want - (Date.now() - t0 - starts[id]);
  if (left > 0) await wait(left);
  ends[id] = Date.now() - t0;
};
const BAR = "pointer-events:none;position:fixed;left:0;right:0;bottom:0;z-index:99999;background:rgba(20,33,61,.94);color:#fff;" +
  "font:600 26px/1.35 system-ui,sans-serif;padding:18px 40px;border-top:4px solid #f4b942;";

async function caption(page, text) {
  if (!process.env.BURN) return;
  await page.evaluate(({ text, BAR }) => {
    let el = document.getElementById("demo-caption");
    if (!el) { el = document.createElement("div"); el.id = "demo-caption"; el.style.cssText = BAR; document.body.appendChild(el); }
    el.textContent = text; el.style.display = "block";
  }, { text, BAR });
}
const hideCaption = (page) => page.evaluate(() => { const e = document.getElementById("demo-caption"); if (e) e.style.display = "none"; });
async function shot(page, id, clip) {
  await hideCaption(page);
  await page.screenshot({ path: path.join(SHOTS, `${id}.png`), ...(clip ? { clip } : {}) });
  await caption(page, STEP[id].caption);
}
async function scrollTo(page, selector) {
  await page.locator(selector).first().evaluate((el) => el.scrollIntoView({ block: "center", behavior: "smooth" }));
  await wait(900);
}
async function smoothScroll(page, px, ms) {
  const steps = 30;
  for (let i = 0; i < steps; i++) { await page.mouse.wheel(0, px / steps); await wait(ms / steps); }
}
async function cardPage(page, id) {
  const s = STEP[id];
  const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;");
  const html = `<!doctype html><meta charset=utf-8><body style="margin:0;background:#14213d;color:#fff;font:28px/1.45 system-ui,sans-serif;
    display:flex;align-items:center;justify-content:center;height:100vh"><div style="max-width:1040px;padding:0 40px">
    <div style="color:#f4b942;font:700 18px system-ui;letter-spacing:.12em;text-transform:uppercase;margin-bottom:14px">AI governance workbench demo</div>
    <h1 style="font-size:44px;line-height:1.2;margin:0 0 28px">${esc(s.title)}</h1>
    <ul style="padding-left:1.1em;margin:0">${s.bullets.map((b) => `<li style="margin:0 0 14px;font-size:${s.bullets.length > 4 ? 24 : 28}px">${esc(b)}</li>`).join("")}</ul>
    </div></body>`;
  await page.setContent(html);
}
async function typeInto(page, sel, text, delay = 28) { await page.locator(sel).click(); await page.locator(sel).pressSequentially(text, { delay }); }

const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 1280, height: 720 }, bypassCSP: true, deviceScaleFactor: 1,
  recordVideo: { dir: TMP, size: { width: 1280, height: 720 } },
});
const page = await ctx.newPage();
const as = (user) => ctx.setExtraHTTPHeaders({ "X-Dev-User": user });
const press = async (sel) => { await Promise.all([page.waitForNavigation({ waitUntil: "load" }), page.locator(sel).click()]); };
const go = async (p) => { await page.goto(BASE + p); await page.waitForLoadState("load"); };
t0 = Date.now();
const mark = (label) => console.log(`${((Date.now() - t0) / 1000).toFixed(1)}s ${label}`);

// intro card
begin("intro"); await cardPage(page, "intro"); await page.screenshot({ path: path.join(DEMO, "poster.png") }); await end("intro", 4000); mark("intro");

// 1. requester fills the form
begin("request"); await as(PRIYA); await go("/new"); await caption(page, STEP.request.caption);
await typeInto(page, "#tool_name", "Quill Desk"); await typeInto(page, "#vendor", "Quill Labs (fictional)");
await typeInto(page, "#use_case", "Reads support tickets and writes replies that it sends to customers on its own.", 12);
await page.locator('input[name="data_classes"][value="customer"]').check();
await page.locator('input[name="autonomy"][value="autonomous"]').check();
await page.locator('input[name="scope"][value="company"]').check();
await scrollTo(page, 'button[type="submit"]'); await wait(800);
await shot(page, "request"); await end("request", 3000);
await press('button[type="submit"]');
const rid = page.url().split("/").pop();
await page.evaluate(() => window.scrollTo(0, 0));
// 2. intake tier
begin("intake"); await caption(page, STEP.intake.caption); await wait(500); await shot(page, "intake"); await end("intake", 4000); mark("intake");

// 3. reviewer A assesses
const csv = readFileSync(path.join(ROOT, "workbench/data/examples/clearpath-answers.csv"), "utf8").trim().split("\n").slice(1);
const answers = {};
for (const raw of csv) { const line = raw.trim(); const m = line.match(/^([A-Z]\d),([a-z]+),?(.*)$/); answers[m[1]] = [m[2], m[3].replace(/^"|"$/g, "")]; }
Object.assign(answers, { T2: ["yes", ""], T3: ["yes", ""], L1: ["partial", "Tool calls logged, arguments not logged"], T4: ["yes", ""], T5: ["partial", "Defenses described, not independently tested"] });
begin("assess"); await as(REV_A); await go(`/requests/${rid}`); await caption(page, STEP.assess.caption);
await scrollTo(page, "h2:has-text('Vendor assessment')"); await wait(1200);
for (const [qid, [ans, note]] of Object.entries(answers)) {
  await page.locator(`select[name="a_${qid}"]`).selectOption(ans);
  if (note) await page.locator(`input[name="n_${qid}"]`).fill(note);
}
await page.evaluate(() => window.scrollTo(0, document.querySelector("h2").offsetTop + 380)); await wait(300);
await shot(page, "assess"); await smoothScroll(page, 1500, 4200);
await end("assess", 6000);
await scrollTo(page, "button:has-text('Save assessment')"); await wait(600);
await press("button:has-text('Save assessment')");
await page.evaluate(() => window.scrollTo(0, 0));
begin("assessed"); await caption(page, STEP.assessed.caption); await wait(400); await shot(page, "assessed"); await end("assessed", 5000); mark("assessed");

// 5. refused: no risk acceptance
begin("refuse1"); await scrollTo(page, "#decision"); await page.locator("#decision").selectOption("approve");
await typeInto(page, "#note", "Looks fine to me.", 25); await caption(page, STEP.refuse1.caption); await wait(700);
await press("button:has-text('Record decision')");
await caption(page, STEP.refuse1.caption); await wait(400);
await shot(page, "refuse1", { x: 0, y: 0, width: 1280, height: 330 }); await end("refuse1", 4500); mark("refuse1");

// 6. refused: same reviewer
begin("refuse2"); await go(`/requests/${rid}`); await caption(page, STEP.refuse2.caption);
await scrollTo(page, "#decision"); await page.locator("#decision").selectOption("approve");
await typeInto(page, "#note", "Approving after review.", 20);
await typeInto(page, "#risk_acceptance", "I accept the residual risk for six months.", 20); await wait(600);
await press("button:has-text('Record decision')");
await caption(page, STEP.refuse2.caption); await wait(400);
await shot(page, "refuse2", { x: 0, y: 0, width: 1280, height: 330 }); await end("refuse2", 4500); mark("refuse2");

// 7. refused: requester opens audit log
begin("refuse3"); await as(PRIYA); await go("/audit"); await caption(page, STEP.refuse3.caption); await wait(400);
await shot(page, "refuse3", { x: 0, y: 0, width: 1280, height: 330 }); await end("refuse3", 4000); mark("refuse3");

// 8. reviewer B decides
begin("approve"); await as(REV_B); await go(`/requests/${rid}`); await caption(page, STEP.approve.caption);
await scrollTo(page, "#decision"); await page.locator("#decision").selectOption("conditional");
await typeInto(page, "#note", "Approved if tool call arguments are logged within 90 days.", 14);
await typeInto(page, "#risk_acceptance", "Accepted by the second reviewer until the logging gap is closed.", 14); await wait(500);
await press("button:has-text('Record decision')");
await page.evaluate(() => window.scrollTo(0, 0)); await caption(page, STEP.approve.caption); await wait(400);
await shot(page, "approve"); await end("approve", 4000); mark("approve");

// 9. inventory
begin("inventory"); await go("/inventory"); await caption(page, STEP.inventory.caption); await wait(400); await shot(page, "inventory"); await end("inventory", 4000); mark("inventory");

// 10. audit log
begin("audit"); await go("/audit"); await caption(page, STEP.audit.caption); await wait(400); await shot(page, "audit"); await end("audit", 5000); mark("audit");

// evidence and limits cards
begin("evidence"); await cardPage(page, "evidence"); await end("evidence", 6000); mark("evidence");
begin("limits"); await cardPage(page, "limits"); await end("limits", 4000); mark("limits");
const total = Date.now() - t0 + 600;
await wait(600);

await ctx.close(); await browser.close(); server.kill();
const webm = readdirSync(TMP).find((f) => f.endsWith(".webm"));
const secs = (ms) => (ms / 1000).toFixed(3);

// ---- captions (WebVTT): the narration split into sentences, timed across each scene -------------
const vttTime = (ms) => { const h = Math.floor(ms / 3600000), m = Math.floor(ms / 60000) % 60, sec = Math.floor(ms / 1000) % 60, r = Math.floor(ms % 1000);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}.${String(r).padStart(3, "0")}`; };
const cues = [];
for (const st of spec.steps) {
  const sentences = st.narration.match(/[^.!?]+[.!?]+(\s|$)/g)?.map((x) => x.trim()) ?? [st.narration];
  const words = sentences.map((x) => x.split(/\s+/).length), sum = words.reduce((a, b) => a + b, 0);
  const speech = Math.min(audioMs(st.id), ends[st.id] - starts[st.id] - 300);
  let at = starts[st.id] + 150;
  sentences.forEach((x, k) => {
    const len = (speech * words[k]) / sum;
    // Two lines at most, about 42 characters each.
    const parts = x.length > 42 ? (() => { const mid = x.lastIndexOf(" ", Math.ceil(x.length / 2) + 6); return [x.slice(0, mid), x.slice(mid + 1)]; })() : [x];
    cues.push(`${vttTime(at)} --> ${vttTime(at + len)}\n${parts.join("\n")}`);
    at += len;
  });
}
writeFileSync(path.join(DEMO, "walkthrough.vtt"), "WEBVTT\n\n" + cues.map((c, i) => `${i + 1}\n${c}`).join("\n\n") + "\n");
writeFileSync(path.join(DEMO, "build", "timeline.json"), JSON.stringify({ starts, ends, total }, null, 1));

// ---- video: picture, optional narration, soft captions ------------------------------------------
const base = ["-y", "-loglevel", "error", "-i", path.join(TMP, webm)];
const have = spec.steps.filter((x) => existsSync(path.join(AUDIO, `${x.id}.wav`)));
const out = path.join(DEMO, "walkthrough.mp4");
const args = [...base];
have.forEach((x) => args.push("-i", path.join(AUDIO, `${x.id}.wav`)));
args.push("-i", path.join(DEMO, "walkthrough.vtt"));
const subIdx = 1 + have.length;
if (have.length) {
  const parts = have.map((x, k) => `[${k + 1}:a]adelay=${starts[x.id]}|${starts[x.id]}[a${k}]`);
  const filter = parts.join(";") + ";" + have.map((_, k) => `[a${k}]`).join("") + `amix=inputs=${have.length}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[aud]`;
  args.push("-filter_complex", filter, "-map", "0:v", "-map", "[aud]", "-map", String(subIdx), "-c:a", "aac", "-b:a", "96k");
} else {
  args.push("-map", "0:v", "-map", String(subIdx), "-an");
}
args.push("-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "27", "-preset", "slow", "-c:s", "mov_text",
  "-metadata:s:s:0", "language=eng", "-metadata:s:s:0", "title=English captions", "-t", secs(total), "-movflags", "+faststart", out);
execFileSync("ffmpeg", args);

// A second file with the captions burned into the picture, for places that don't show caption tracks.
const burned = path.join(DEMO, "walkthrough-open-captions.mp4");
const style = "FontName=DejaVu Sans,FontSize=12,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00201008,BorderStyle=1,Outline=1.8,Shadow=0,MarginV=18";
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", out, "-vf", `subtitles=${path.join(DEMO, "walkthrough.vtt")}:force_style='${style}'`,
  "-map", "0:v", ...(have.length ? ["-map", "0:a", "-c:a", "copy"] : ["-an"]), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "27", "-preset", "slow", "-movflags", "+faststart", burned]);

// The replay page reads its steps from steps.js (one source: build/steps.json).
writeFileSync(path.join(DEMO, "steps.js"), "// Generated from build/steps.json by build/record.mjs. Do not edit by hand.\nwindow.DEMO = " + JSON.stringify(spec, null, 1) + ";\n");
console.log(`done: ${secs(total)}s, narration files used: ${have.length}`);
