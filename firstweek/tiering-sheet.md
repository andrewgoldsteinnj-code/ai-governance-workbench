# Risk tiering sheet

One rule, small enough to say in one breath: the highest of the data level and the action level sets the base, and company-wide use adds one. The same rule is in `workbench/risk.py` (DECISIONS D2).

## Step 1: score the three answers from the intake form

| Question 5, most sensitive data | Points |
|---|---|
| Public | 0 |
| Internal business | 1 |
| Customer or employee | 2 |
| Regulated | 3 |

| Question 6, what it can do | Points |
|---|---|
| Answers questions only | 0 |
| Reads company files or systems | 1 |
| Acts, with a person approving each action | 2 |
| Acts on its own | 3 |

| Question 2, who uses it | Points |
|---|---|
| One team or one department | 0 |
| The whole company | 1 |

Base = the higher of the data points and the action points. Add the scope point. 0 or 1 is Low, 2 is Medium, 3 or more is High.

## Step 2: look it up

| Most sensitive data | What it can do | One team or department | Whole company |
|---|---|---|---|
| Public | Answers only | Low | Low |
| Public | Reads systems | Low | Medium |
| Public | Acts, person approves | Medium | High |
| Public | Acts alone | High | High |
| Internal | Answers only | Low | Medium |
| Internal | Reads systems | Low | Medium |
| Internal | Acts, person approves | Medium | High |
| Internal | Acts alone | High | High |
| Customer or employee | Answers only | Medium | High |
| Customer or employee | Reads systems | Medium | High |
| Customer or employee | Acts, person approves | Medium | High |
| Customer or employee | Acts alone | High | High |
| Regulated | Answers only | High | High |
| Regulated | Reads systems | High | High |
| Regulated | Acts, person approves | High | High |
| Regulated | Acts alone | High | High |

## Step 3: combine with the vendor

For a bought tool, the final tier is the higher of this tier and the vendor tier from [vendor-triage.md](vendor-triage.md) or the full questionnaire. Any unmet hard stop makes the final tier High.

## Step 4: the three-property check (for anything that acts)

Ask three questions. Can it reach private data? Does it read text from outside? Can it act outward (send, pay, delete)? All three together with nobody approving each action is the top concern, and the usual answer is to redesign, not to add paperwork. This is a common rule of thumb, not a standard. It does not change the tier. It changes which controls come first.

## Overrides
A reviewer may raise a tier with a written reason. Lowering a tier below the table needs a second person. Both go in the memo.

## Known limits
- The thresholds are judgment, not calibrated on real reviews.
- Reading the intake answers is only as good as the answers. Vendor claims are claims until evidence is attached.
