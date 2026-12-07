# Recorded demo

A static walkthrough of the workbench: a captioned video and a click-through replay. Plain HTML, CSS and JavaScript. No server, no build step for the page itself, no network calls, no storage, no third-party scripts (the page's own CSP enforces that).

Everything on screen is fictional demo data from a local run of the real app on 2026-12-07.

| File | What it is |
|---|---|
| index.html, replay.css, replay.js | The page |
| steps.js | The step text, generated from build/steps.json |
| shots/ | One screenshot per step, captured from the real app |
| walkthrough.mp4, poster.png | The captioned video (no sound) and its still |
| build/ | The script that records the video and screenshots again |

## View it
Open `demo/index.html` in a browser, or `python3 -m http.server -d demo 8080` and open http://127.0.0.1:8080/.

## Put it on GitHub Pages
GitHub Pages serves plain files from a repo as a website, free, with nothing running behind it. Copy this folder (without `build/`) into the public portfolio site repo, for example as `workbench-demo/`, and open a pull request there. Nothing is published until that pull request is merged.

## Record it again
Needs python3, node, ffmpeg and the `playwright` node package with Chromium. These are not dependencies of the app.
```
node demo/build/record.mjs
```
The script starts the app on port 8765 with a temporary database and fictional users, drives it in a headless browser, and rewrites `walkthrough.mp4`, `poster.png`, `shots/` and `steps.js`. Edit the captions in `build/steps.json`.

## Known limits
- The video has captions and no narration.
- The screens come from a local run, not from Azure or Google Cloud. The workbench's own README says how far each cloud run got.
- The security evidence card summarizes notes in DECISIONS.md and PROGRESS.md. It is a code read by a fresh reviewer, not a formal audit.
