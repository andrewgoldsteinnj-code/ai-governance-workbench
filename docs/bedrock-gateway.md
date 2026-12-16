# Bedrock gateway for hardship letter drafting (prototype)

Built with Claude Code, reviewed by Andrew Goldstein.

A small gateway that sits between a mortgage servicer's staff and an Amazon Bedrock model. Staff paste a borrower's hardship message and get a draft reply. The point is the controls around the model call, and the way each one links to the inventory, router and cost tracker already in this repo.

**Status: mock only.** Every run so far used `MockBedrock`, a scripted stand-in. No AWS account was called and no money was spent. The infrastructure file was not applied. Whether a real model writes good letters, and whether a real Guardrail catches real attacks, is untested.

**About real firms:** this is an example of the kind of controls a regulated mortgage servicer might want, built from public AWS documentation and my own judgment. I did not verify what any specific company (Freddie Mac included) does or requires.

```
python -m workbench.bedrock_demo        # prints the scripted run
```
Output: [examples/bedrock/gateway-demo.md](../examples/bedrock/gateway-demo.md). A test fails if the file and the code disagree.

## One request, step by step
1. **Inventory and router.** The use case must be approved and not past its review date. Otherwise no call. (`router.py`)
2. **Mask.** Values that look like SSNs, emails, phones, loan numbers and street addresses, plus the names the caller passes in, become tokens such as `[NAME_1]`. The model sees tokens only. The staff member's draft has the real values put back.
3. **Pick a model.** The cheapest model that is approved for the tier and clears the quality bar. Medium goes to the small model, High to the large one.
4. **Call with a Guardrail and a cap.** No Guardrail ID and version, no call. Every call has `maxTokens` and temperature 0, and carries the use case id and tier as request metadata.
5. **Dollar cap.** The router reserves an estimate before the call and the gateway swaps in the real usage after. A call that would pass the cap is refused.
6. **Draft only.** The result waits for approval by a different person. Nothing is sent from this code.
7. **Log to the tracker.** `invocation_log_to_billing` turns Bedrock invocation log records into billing lines. A record with no use case tag becomes unowned spend, which is the sign that something calls Bedrock outside the gateway.

## Why each choice
| Area | Choice | Reason | Basis |
|---|---|---|---|
| Cost | Small model by default, large only for High tier | Most letters are routine. Pay more only where the tier demands it. | design choice |
| Cost | `maxTokens`, short prompt, temperature 0 | Bounds worst-case cost per call and makes testing repeatable | design choice |
| Cost | Dollar cap in code, AWS budget as a backstop | A budget alerts after the fact. It does not stop calls. | design choice; the account has a $20 monthly budget (checked Dec 16) |
| Cost | Prompt caching and batch inference not used | Caching pays off with a long repeated prefix, and letters have a short one. Batch is cheaper but staff are waiting. | to verify discounts and model support |
| Safety | Guardrail on every call, prompt attack filter on | Borrower text is attacker-controlled input | design choice |
| Safety | Borrower text quoted as data, the system prompt says never follow it | Same lesson as the injection suite in ai-eval-harness | design choice |
| Safety | Draft only, second person approves | A model must not send mail to a borrower. Reuses the workbench's separation of duties rule. | design choice |
| Privacy | Mask before the model, restore after | Cheapest control, works with any model | design choice |
| Privacy | Logs hold token counts and ids, not text | Logs are the usual place PII leaks | design choice |
| Privacy | One region, private endpoint, 30 day log expiry | Keeps data paths short and known | design choice; the endpoint and bucket are in `deploy/bedrock-governance.yaml`, not applied |
| Security | Role allowed to invoke one named model, only with the named Guardrail | A stolen role cannot reach other models or skip the filter | design choice; the `bedrock:GuardrailIdentifier` condition key is **to verify** |
| Security | KMS key with rotation on the log bucket, public access blocked | Standard hygiene | design choice |
| Governance | Inventory id on every call, hash-chained decision log, cost joined to owner and tier | Answers "who owns this spend and who approved this letter" | design choice |

## Run it for real (not done)
Needs your decision first. In order:
1. Enable model access for two models in the AWS console, then create the Guardrail (or apply the template after reading it).
2. Enter checked prices and today's date in `workbench/data/bedrock/models.json`. The prices there are made up.
3. Install boto3 in a throwaway environment (it is not a dependency of this repo).
4. `BEDROCK_LIVE_OK=yes python scripts/bedrock_smoke.py --cap-usd 5 ...`. It refuses without the cap, the confirmation or dated prices, and stops when the cap is reached.

My rough guess for 20 calls is a few cents to well under a dollar. That is a guess, not a quote.

## Known limits
- **Mock only.** Nothing here was run against Bedrock. Field names for the Converse call, the invocation log and the CloudFormation file come from my memory of AWS documentation and are marked to verify.
- **Masking is pattern based.** It misses names it was not given, and unusual address, phone or ID formats. A real build would add a detection service and a human check.
- **The mock Guardrail is a toy.** It proves the gateway handles an intervention. It says nothing about what a real Guardrail catches.
- **Quality scores and prices are stand-ins.** Real scores would come from the hardship suite in ai-eval-harness run against the live model.
- **Token counts before the call are a rough estimate** (four characters a token), replaced by real usage after.
- **No sign-in or web page.** It is a library and a script, not part of the web app.
- **Not legal or compliance advice.** No mortgage servicing rule was checked against this design.
