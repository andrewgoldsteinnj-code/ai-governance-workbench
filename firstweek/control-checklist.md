# Control and evidence checklist

For one AI use case, after it has a tier. A control is only counted when there is evidence for it, and evidence has a date. "Required at" says the lowest tier where the control is required. Everything required at Low is also required at Medium and High.

Use case:
Tier (from [tiering-sheet.md](tiering-sheet.md)):
Reviewer:
Date:

Status words: **met** (evidence attached and dated), **gap** (not met, with a plan and a date), **accepted** (not met, risk accepted in writing, see the memo), **n/a** (say why).

| # | Control | Required at | Evidence to ask for | Owner | Status |
|---|---|---|---|---|---|
| 1 | A named owner, one person, who can answer for it | Low | Name and role in the inventory entry | Business | |
| 2 | An entry in the AI inventory with tier, vendor, data it sees and next review date | Low | Inventory record | Risk | |
| 3 | A way to turn it off, and a person who can do it today | Low | Written steps, tested once, date of the test | Business and IT | |
| 4 | Data it sees matches what the intake form says | Low | Data flow sketch or vendor data list | Business | |
| 5 | Vendor retention and training on our data: off or limited, in the contract | Low | Contract clause (triage D1) | Procurement | |
| 6 | Its own identity and permissions, not a shared or personal account | Medium | Identity list, the permissions granted, who approved them | IT | |
| 7 | Least privilege: only the tools and data the use case needs, everything else denied | Medium | Permission list compared with the intake form | IT | |
| 8 | Logging of what it did: who, what, when, and the decision | Medium | A sample log and where it is kept and for how long | IT | |
| 9 | Text from outside (email, files, web) is treated as data, not instructions | Medium | Design note, plus injection test results | Engineering | |
| 10 | A person reviews output that affects a decision about a person | Medium | Review step written down, a sample of reviewed items | Business | |
| 11 | Vendor triage done, hard stops cleared | Medium | Completed [vendor-triage.md](vendor-triage.md) with evidence | Risk | |
| 12 | Approval before any outward action (send, pay, change, delete) | High | Approval step in the flow, tested | Engineering | |
| 13 | Injection and misuse tests run before launch and on each release | High | Test list, results, date, who ran them | Engineering | |
| 14 | Monitoring with named indicators and a trigger for pulling it back | High | Indicator list, thresholds, who watches, the pull-back step | Business and Risk | |
| 15 | Full vendor questionnaire, with exit plan and fallback if the vendor fails | High | Questionnaire and report, exit plan | Risk | |
| 16 | Written risk acceptance for any gap or hard stop, by someone with authority to accept it | High | Signed memo, see [risk-memo.md](risk-memo.md) | Decision maker | |
| 17 | A second reviewer approves the decision | High | Reviewer names on the memo | Risk | |
| 18 | Review date set by tier: Low 24 months, Medium 12, High 6 | Low | Date in the inventory | Risk | |

## Key risk indicators to propose at launch
Countable and not copied from any real program:
- Share of AI use cases in the inventory with a current review.
- Use cases running on a shared or personal credential.
- Injection test pass rate per release.
- Blocked or denied action count.
- Cost per task against budget.
- Human override rate. A rate that is always zero is a warning sign, not a good score.

## Known limits
- The assignment of controls to tiers is judgment. A real framework will have its own list and this should be mapped to it.
- "Evidence" here means documents and test results someone can open. A statement is not evidence.
- No framework IDs were added. The vendor questions carry NIST AI RMF and ISO/IEC 42001 mappings, checked at category level, in `workbench/data/questions.csv`.
