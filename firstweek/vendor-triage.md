# Vendor triage: twelve questions

Send these before the full 34-question questionnaire. Each one is phrased so yes is the lower-risk answer. A yes is the vendor's claim until the evidence is attached. The text is copied from `workbench/data/questions.csv`, and a test keeps them in step. Hard stops are marked, and all five hard stops in the full questionnaire are here.

| # | ID | Question | Evidence to ask for | Hard stop |
|---|---|---|---|---|
| 1 | D1 | Is training on our data (prompts, files, outputs) off by default, for you and your model providers, and written into the contract? | Contract clause or DPA section | yes |
| 2 | D3 | Can you list where our data is processed and stored, and every subprocessor (including model providers) that sees it? | Subprocessor list with regions |  |
| 3 | D5 | Can you delete all of our data on request and confirm it in writing? | Deletion procedure |  |
| 4 | M1 | Which foundation models do you use, from which providers, and how will we be told when they change? | Model list and change notice process |  |
| 5 | S2 | Do you test for prompt injection, both direct and through content the AI reads, and can you share the latest results and fixes? | Red team or pen test summary |  |
| 6 | S4 | Is each customer's data and context isolated from other customers', with a documented design? | Architecture description | yes |
| 7 | T2 | Can we limit which tools each agent and user can use, with everything else denied by default? | Admin guide | yes |
| 8 | T3 | Can we require a person to approve high-impact actions, like sending data outside, payments or deletes? | Admin guide |  |
| 9 | T5 | Do you have tested defenses that stop instructions hidden in files, web pages or emails from triggering tool calls? | Design description and test results |  |
| 10 | L1 | Do you log every tool call with agent identity, tool, arguments, decision and time? | Sample log entry | yes |
| 11 | L3 | Is incident notification to us in the contract, with a set timeline and a named contact? | Contract clause | yes |
| 12 | L5 | Can we turn off the AI features or a single agent ourselves, right away? | Admin guide |  |

## How to read the answers

- Any hard stop answered no, or with no evidence: the final tier is High, and the use case needs a written risk acceptance (see [risk-memo.md](risk-memo.md)).
- Three or more other answers of no: treat the vendor as Medium at least, and run the full questionnaire before anything else. (A rule of thumb for this kit, not part of the scorer.)
- All twelve yes with evidence: this is a good sign, not a clearance. Run the full questionnaire for Medium and High tier use cases.

The full set, the scorer and fictional example vendors are in [ai-vendor-risk](https://github.com/andrewgoldsteinnj-code/ai-vendor-risk). The scorer here is `workbench/vendor_risk.py`.

## Known limits

- Twelve questions do not cover everything. They cover the cases that most often end a review early.
- The choice of these twelve is judgment. The hard stops are the only part that comes from the questionnaire's own rules.
