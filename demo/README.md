# Recorded demo

A static walkthrough of the workbench: a captioned video and a click-through replay. Plain HTML, CSS and JavaScript. No server, no build step for the page itself, no network calls, no storage, no third-party scripts (the page's own CSP enforces that).

Everything on screen is fictional demo data from a local run of the real app on 2026-12-07.

| File | What it is |
|---|---|
| index.html, replay.css, replay.js | The page |
| steps.js | The step text, generated from build/steps.json |
| shots/ | One screenshot per step, captured from the real app |
| walkthrough.mp4, walkthrough.vtt, poster.png | The video with a synthetic voice and a closed caption track, the same captions as a file, and the still |
| walkthrough-open-captions.mp4 | The same video with the captions burned into the picture, for places that ignore caption tracks |
| build/ | The scripts that make the narration and record the video and screenshots again |

## View it
Caption tracks only load over http, so use a local server: `python3 -m http.server -d demo 8080` and open http://127.0.0.1:8080/.

## Put it on GitHub Pages
GitHub Pages serves plain files from a repo as a website, free, with nothing running behind it. Copy `index.html`, `replay.css`, `replay.js`, `steps.js`, `poster.png`, `shots/`, `walkthrough.mp4`, `walkthrough.vtt` and `walkthrough-open-captions.mp4` (not `build/` or this README) into the public portfolio site repo, for example as `workbench-demo/`, and open a pull request there. Nothing is published until that pull request is merged.

## Make the voice again
`build/narrate.py` turns the `narration` lines in `build/steps.json` into one WAV per step with Kokoro-82M (Apache-2.0) on the CPU. Read its header first: it checks the model and voice files against the SHA-256 values in the Kokoro vetting report and refuses to run on a mismatch, loads safetensors only, and uses only three reviewed model files from the Kokoro package. The voice is synthetic, and the page says so.

## Record it again
Needs python3, node, ffmpeg and the `playwright` node package with Chromium. These are not dependencies of the app.
```
node demo/build/record.mjs
```
If `build/audio/` holds the narration, each scene lasts as long as its line. Without it the script estimates the timing and makes a silent video with captions. The script starts the app on port 8765 with a temporary database and fictional users, drives it in a headless browser, and rewrites the videos, `walkthrough.vtt`, `poster.png`, `shots/` and `steps.js`. Edit the captions in `build/steps.json`.

## Known limits
- The narration is a synthetic voice (Kokoro, af_heart) with American English pronunciation from a word list. Listen to it before sharing; names such as Priya are respelled by hand.
- The screens come from a local run, not from Azure or Google Cloud. The workbench's own README says how far each cloud run got.
- The security evidence card summarizes notes in DECISIONS.md and PROGRESS.md. It is a code read by a fresh reviewer, not a formal audit.
