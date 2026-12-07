// Generated from build/steps.json by build/record.mjs. Do not edit by hand.
window.DEMO = {
 "recorded": "2026-12-07",
 "steps": [
  {
   "id": "intro",
   "kind": "card",
   "title": "AI Governance Workbench: walkthrough",
   "caption": "A small web app for approving AI tools.",
   "bullets": [
    "Request, vendor assessment, decision, inventory and a tamper-evident audit log.",
    "Everything on screen is fictional demo data from a local run. There is no live service behind this page.",
    "Built with Claude Code, reviewed by Andrew Goldstein."
   ],
   "narration": "This is the AI Governance Workbench, a small web app for approving AI tools. Everything here is fictional demo data."
  },
  {
   "id": "request",
   "kind": "shot",
   "title": "1. A requester asks for a tool",
   "caption": "Priya, a requester, asks to use a new AI tool and says what data it sees and what it can do.",
   "detail": "The form asks what the tool is for, what data it will see, what it can do and who will use it. Nothing here is scored by a person yet.",
   "narration": "A requester, Priya, asks to use a new AI tool. She says what data it will see and what it can do."
  },
  {
   "id": "intake",
   "kind": "shot",
   "title": "2. The intake answers set a first tier",
   "caption": "Customer data, an agent that acts on its own, the whole company: the intake tier is High.",
   "detail": "One rule, written in code and tested: the highest of the data level and the autonomy level, plus one if the whole company will use it. 0 to 1 is Low, 2 is Medium, 3 or more is High.",
   "narration": "Those answers set a first risk tier. Customer data, an agent acting on its own, and company-wide use make it High."
  },
  {
   "id": "assess",
   "kind": "shot",
   "title": "3. A different person assesses the vendor",
   "caption": "Reviewer A answers the 34 vendor questions from the vendor's evidence. The requester can't do this for their own request.",
   "detail": "Each question names the evidence to ask for. Each maps to NIST AI RMF and ISO/IEC 42001 areas. Yes is always the lower-risk answer.",
   "narration": "A reviewer, not the requester, answers thirty-four vendor questions from the vendor's evidence."
  },
  {
   "id": "assessed",
   "kind": "shot",
   "title": "4. Vendor score and intake tier combine",
   "caption": "The higher tier wins. Any hard stop that is not fully met is listed and forces High.",
   "detail": "The final tier is the higher of the intake tier and the vendor questionnaire tier. Gaps in the vendor's answers are listed with their framework references.",
   "narration": "The vendor score and intake tier combine, and the higher one wins. Any unmet hard stop forces High."
  },
  {
   "id": "refuse1",
   "kind": "shot",
   "title": "5. Refused: no written risk acceptance",
   "caption": "Reviewer A tries to approve a High tier request with no written risk acceptance. Refused.",
   "detail": "Approving a High tier request, or one with an unmet hard stop, needs a written risk acceptance of at least 20 characters.",
   "narration": "The reviewer tries to approve without a written risk acceptance. The app refuses."
  },
  {
   "id": "refuse2",
   "kind": "shot",
   "title": "6. Refused: same person assessed and approved",
   "caption": "With a risk acceptance, the same reviewer still can't approve what they assessed. Refused and logged.",
   "detail": "A High tier request needs a different reviewer to approve it than the one who assessed it. The denial is written to the audit log.",
   "narration": "Even with a risk acceptance, the reviewer who assessed it can't approve a High tier request. Refused, and logged."
  },
  {
   "id": "refuse3",
   "kind": "shot",
   "title": "7. Refused: a requester opens the audit log",
   "caption": "Priya tries to open the audit log. Only reviewers can. Refused.",
   "detail": "Access rules live in one file with tests. A request outside a person's role gets a plain message, not a stack trace.",
   "narration": "Now the requester tries to open the audit log. Only reviewers can."
  },
  {
   "id": "approve",
   "kind": "shot",
   "title": "8. A second reviewer decides",
   "caption": "Reviewer B, a different person, approves with a written reason, conditions and a risk acceptance.",
   "detail": "The decision records who decided, why, and the date the tool must be reviewed again.",
   "narration": "A second reviewer approves, with a written reason, conditions and a risk acceptance."
  },
  {
   "id": "inventory",
   "kind": "shot",
   "title": "9. The inventory keeps a review date",
   "caption": "The tool joins the inventory with a review date. High tier is reviewed again in 6 months.",
   "detail": "Low tier is reviewed every 24 months, Medium every 12, High every 6. The Clearpath Notes row is fictional sample data that ships with the app.",
   "narration": "The tool joins the inventory with a review date. For High tier, that is six months."
  },
  {
   "id": "audit",
   "kind": "shot",
   "title": "10. The audit log records everything, refusals included",
   "caption": "Every step is logged, including the denied attempt. Each row holds the hash of the one before it.",
   "detail": "Editing or deleting a row in the middle breaks the chain, and the page says so.",
   "narration": "Every step is logged, refusals included. Each row holds the hash of the one before it, so a change in the middle breaks the chain."
  },
  {
   "id": "evidence",
   "kind": "card",
   "title": "Security evidence",
   "caption": "Security evidence: an independent read of the sign-in code, and a hosted version that stays private.",
   "bullets": [
    "A fresh reviewer read the sign-in code and ran forged tokens against it.",
    "Result: no way to forge a token or get past the checks. Four low issues were found and fixed, each with a test.",
    "The hosted version stays private. Anonymous callers are refused.",
    "A code read, not a formal audit."
   ],
   "narration": "On security: a fresh reviewer read the sign-in code and tried forged tokens against it. They found no way to forge a token, and four low issues were fixed. This was a code read, not a formal audit."
  },
  {
   "id": "limits",
   "kind": "card",
   "title": "What this is, and is not",
   "caption": "Recorded from a local run with fictional data.",
   "bullets": [
    "Recorded on 2026-12-07 from the real app running locally, with fictional people, vendors and answers.",
    "The risk rules and weights are one practitioner's judgment, not calibrated against real reviews."
   ],
   "narration": "This was recorded from a local run with fictional data."
  }
 ]
};
