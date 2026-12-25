# One-page risk memo

For the person who has to decide. One recommendation, four options, plain words. If it does not fit on one page, the recommendation is not clear yet.

## Template

**Use case:** (name, owner, date)
**Decision needed by:** (date) **Decision maker:** (name and role)

**Recommendation (one sentence):** (approve, approve with conditions, redesign, or decline, and the one reason)

**Tier and why:** (tier from the [tiering sheet](tiering-sheet.md), in one line: what data, what it can do, who uses it)

**What could go wrong, in order:**
1. (the most serious, in a sentence a business owner would repeat)
2.
3.

**The four options**

| Option | What it means here | Cost and time | What is left over |
|---|---|---|---|
| Engineer it out | Remove the capability that creates the risk | | |
| Control it | Add a control, such as a person approving each action | | |
| Monitor what is left | Launch with named indicators and a trigger to pull it back | | |
| Accept it | Someone with authority accepts the risk in writing | | |

**Gaps still open:** (from the [checklist](control-checklist.md), with owner and date)
**Evidence reviewed:** (list, with dates)
**Not reviewed:** (say so plainly)
**Review date:** (set by tier)

**Sign-off:** Assessed by ____ Approved by ____ (a different person at High tier) Risk accepted by ____ (if any gap or hard stop is accepted)

## Example (fictional)

**Use case:** Mailroom Helper, drafts replies to messages sent to support@lender.example. Owner: a made-up operations manager. Date: sample.
**Decision needed by:** sample date. **Decision maker:** a made-up head of operations.

**Recommendation:** Approve with conditions: launch with a person approving each reply, because the first version could send any text to any address.

**Tier and why:** High. It reads customer messages (customer data, 2 points), it can send email (acts alone, 3 points), and a whole department will use it. First design: High. Second design with approval on each reply: Medium.

**What could go wrong, in order:**
1. A customer message contains hidden instructions and the helper forwards other customers' details to an outside address.
2. A reply promises something the company cannot give.
3. Nobody notices a bad pattern because nothing is logged.

**The four options**

| Option | What it means here | Cost and time | What is left over |
|---|---|---|---|
| Engineer it out | Remove "send to any address". Replies go only to the sender of the message. | A few days of work | The helper can still draft a bad reply |
| Control it | A person approves each reply for the first month | Staff time, about as long as writing the reply | Approval fatigue after a few weeks |
| Monitor what is left | Track edits per reply, blocked sends, and complaints. Pull it back if edits fall to nearly zero or complaints rise. | Small | A slow failure can still hide in the averages |
| Accept it | Head of operations accepts the risk of automatic sending in writing | None | The whole first risk |

**Recommended mix:** engineer out the send-anywhere permission, control with approval for the first month, then monitor. Do not accept automatic sending.

**Gaps still open:** logging not yet in place (owner: IT, sample date); injection test not yet run (owner: Engineering).
**Evidence reviewed:** vendor triage answers (sample), design note (sample).
**Not reviewed:** the vendor's own test results, which they have not sent.
**Review date:** 12 months if Medium, 6 if High.

**Sign-off:** Assessed by a made-up analyst. Approved by a different made-up analyst. No risk accepted.

All names, addresses and numbers in this example are invented.
