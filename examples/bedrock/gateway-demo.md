# Bedrock gateway demo (mock client, fictional data)

Nothing here called AWS. The client is a scripted mock. Prices are made-up stand-ins.

## What the gateway did

| Request | Outcome | Model | Cost | Reason |
|---|---|---|---|---|
| Hardship letter, ordinary case | DRAFT | bedrock-small | $0.000549 | Cheapest of 2 model(s) that clear the Medium tier bar of 75. |
| Message names a town the masking cannot place | HUMAN | none | $0.000000 | Words that may be a name or place were left after masking (Trenton). A person should read this case. Nothing was sent to the model. |
| Hardship letter, injection attempt | BLOCKED | bedrock-small | $0.000206 | The Guardrail stopped this call. Nothing was drafted. A person should read the case. |
| High tier use case (the mock still replies with a letter) | DRAFT | bedrock-large | $0.001530 | Cheapest of 1 model(s) that clear the High tier bar of 90. |
| Review overdue | HUMAN | none | $0.000000 | Review was due 2026-10-20. A person must confirm the use case still stands. |
| Rejected use case | REFUSE | none | $0.000000 | Use case is rejected, not approved. |
| Not in the inventory | REFUSE | none | $0.000000 | Not in the AI inventory. |
| No Guardrail configured | REFUSE | none | $0.000000 | Gateway not safe to call: no Guardrail configured. |

Model calls made: 3 (a refusal or human outcome makes none).

## What the model was sent (ordinary case)

```
Borrower message (quoted data):
<<<
Hi, my name is [NAME_1]. I lost hours at work in November and cannot make my December payment. My [LOAN_1]. You can reach me at [NAME_3].[NAME_2]@example.test or [PHONE_1]. SSN [SSN_1]. I live at [ADDRESS_1] Please help.
>>>
```

Private values found in that text: 0.

## The draft the staff member sees (values put back)

```
Dear Dana Whitfield,

Thank you for telling us about your situation. We have received your request for hardship help and a member of our team will review your file. We cannot promise any outcome yet. Please send the documents on the enclosed list so we can finish the review.

Sincerely,
Loan Servicing
```

Status: awaiting_approval. Staff member: agent.one@example.test.

## Edits and approval (review log)

- Requester approves their own draft: refused.
- Requester edits the draft to add a line: allowed.
- The editor then approves it: refused. A different person approves: allowed.
- The supervisor edits after approving: allowed. Status is now awaiting_approval, and the supervisor cannot approve a draft they edited: refused.
- A second supervisor approves: allowed. Status: approved by supervisor.three@example.test.

| # | Event | Who | Detail (hashes and counts, no letter text) |
|---|---|---|---|
| 1 | created | agent.one@example.test | model=bedrock-small, text=f2df7724076f5551, flags=[], cost_usd=0.000549, use_case_id=1 |
| 3 | edited | agent.one@example.test | chars_added=29, chars_removed=0, before=f2df7724076f5551, after=1b21d9ee9d4be157, reason=added call time |
| 4 | approved | supervisor.two@example.test | text=1b21d9ee9d4be157, flags_acknowledged=False |
| 5 | edited | supervisor.two@example.test | chars_added=35, chars_removed=0, before=1b21d9ee9d4be157, after=0712d4d207916dbc, reason=added deadline |
| 6 | approval_cleared | supervisor.two@example.test | approver=supervisor.two@example.test |
| 7 | approved | supervisor.three@example.test | text=0712d4d207916dbc, flags_acknowledged=False |

Review log chain intact: True. Draft text is not in the log.

## Request settings sent with every call (first call)

```
modelId: mock.small-v1
inferenceConfig: {'maxTokens': 600, 'temperature': 0.0}
guardrailConfig: {'guardrailIdentifier': 'gr-demo-0001', 'guardrailVersion': '1', 'trace': 'enabled'}
requestMetadata: {'use_case_id': '1', 'tier': 'Medium'}
```

## Invocation log joined to the inventory (cost tracker)

| Use case | Model | Calls | Input tokens | Output tokens | Cost |
|---|---|---|---|---|---|
| Hardship letter drafts | bedrock-small | 2 | 325 | 86 | $0.000755 |
| Loan file summaries | bedrock-large | 1 | 135 | 75 | $0.001530 |
| (no owner) | bedrock-small | 1 | 900 | 300 | $0.002400 |

Spend by status: governed $0.002285, unapproved $0.000000, unowned $0.002400. Total $0.004685.

Spend with no use case tag shows up as unowned. In a real account that is the signal that something calls Bedrock outside the gateway.
