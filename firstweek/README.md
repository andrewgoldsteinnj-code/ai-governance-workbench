# First-week kit for an AI risk role

Five one-page tools for the first week of a job that reviews AI use cases: intake form, risk tiering sheet, control and evidence checklist, vendor triage questions, and a one-page risk memo. Two more pages cover the routine work after that: [routine templates](routine-templates.md) and a weekly [Friday scan](friday-scan.md). They are plain Markdown so they can be copied into whatever a team already uses.

Built with Claude Code, reviewed by Andrew Goldstein.

Assumption: written with an AI risk role at a large lender in mind, but nothing here depends on one employer. Every name, vendor and number in the examples is made up, and the `.example` domain is reserved and cannot be a real site.

## The flow

1. [Intake form](intake-form.md): the business owner fills it in. Ten questions, no jargon.
2. [Tiering sheet](tiering-sheet.md): the reviewer reads the answers and sets a tier. The rule is the same one the workbench app uses, and a test keeps the sheet and the code in agreement.
3. [Vendor triage](vendor-triage.md): twelve questions to send a vendor before the full 34-question questionnaire. Includes every hard stop.
4. [Control and evidence checklist](control-checklist.md): what the tier requires, what proof to ask for, and who owns each item.
5. [Risk memo](risk-memo.md): one page for the decision maker, with one recommendation and four options. A filled-in fictional example is included.

## After the first week
- [Routine templates](routine-templates.md): ten drafts for triage replies, "can I use this tool?", chasing evidence, the risk log, the weekly note, the team check-in, indicators, access and vendor reviews, and the committee update. Edit and send them yourself.
- [Friday scan](friday-scan.md): what changed in AI law and risk, does it touch us, who needs to know. Issue 1 was written from secondary sources only.

## What these are not
- They are not any company's policy. A real team has its own framework, and these should be mapped to it, not used instead of it.
- The tier thresholds are judgment calls (DECISIONS D2). They have not been tested against real reviews.
- No framework control IDs are added here. The questions carry NIST AI RMF and ISO/IEC 42001 mappings checked at category level in [ai-vendor-risk](https://github.com/andrewgoldsteinnj-code/ai-vendor-risk).
- Nothing here has been used on a real use case. The example memo is fiction.

## Tests
`tests/test_firstweek.py` checks that the tiering matrix matches `workbench/risk.py` for every combination, that the vendor triage questions exist in the vendored questionnaire and include all hard stops, and that every file in the kit has the sections it promises.
