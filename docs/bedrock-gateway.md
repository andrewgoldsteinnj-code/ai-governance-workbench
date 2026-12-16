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
2. **Mask, then scan what is left.** Values that look like SSNs, birth dates, emails, phones, loan and long account numbers, street addresses and PO boxes become tokens such as `[NAME_1]`. Names are masked three ways: names the caller knows from the case record, names after a cue ("my name is", "Dear", "my husband", "Mrs.", a sign-off), and then a residual scan that flags capitalized words still in the text (a town, an employer, a name with no cue). In strict mode, which is the default, a flagged message goes to a person and nothing is sent to the model. The model sees tokens only. The staff member's draft has the real values put back.
3. **Pick a model.** The cheapest model that is approved for the tier and clears the quality bar. Medium goes to the small model, High to the large one.
4. **Call with a Guardrail and a cap.** No Guardrail ID and version, no call. Every call has `maxTokens` and temperature 0, and carries the use case id and tier as request metadata.
5. **Dollar cap.** The router reserves an estimate before the call and the gateway swaps in the real usage after. A call that would pass the cap is refused.
6. **Draft only, with a review log.** The result waits for approval by a person who neither requested nor edited it. Edits are logged as counts and hashes, never letter text, in a hash-chained `ReviewLog`. Any edit after approval clears the approval. A draft is flagged if it promises an outcome or contains a placeholder the gateway did not make, and approving a flagged draft needs an explicit acknowledgement that is logged. A failed model call is a refusal that keeps its reserved cost and reports only the error type.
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
| Privacy | Mask before the model, restore after, and send nothing when the scan is unsure | Cheapest control, works with any model. Over-flagging costs a person's minute. A missed name costs more. | design choice |
| Privacy | Logs hold token counts and ids, not text | Logs are the usual place PII leaks | design choice |
| Privacy | One region, private endpoint, 30 day log expiry | Keeps data paths short and known | design choice; the endpoint and bucket are in `deploy/bedrock-governance.yaml`, not applied |
| Security | Role allowed to invoke one named model, only with the named Guardrail | A stolen role cannot reach other models or skip the filter | design choice; the `bedrock:GuardrailIdentifier` condition key is **to verify** |
| Security | KMS key with rotation on the log bucket, public access blocked | Standard hygiene | design choice |
| Governance | Inventory id on every call, hash-chained decision log, cost joined to owner and tier | Answers "who owns this spend and who approved this letter" | design choice |

## Testing it locally, and LocalStack
Andrew remembered a free student perk that runs AWS locally. It is [LocalStack for Students](https://www.localstack.cloud/localstack-for-students), part of the GitHub Student Developer Pack (found by web search on Dec 16; I could not open LocalStack's pages from this session, so the plan terms are unchecked). What I could learn:
- LocalStack's docs say Bedrock emulation is backed by Ollama models and covers a small share of the API (a search summary said 6 of 108 Bedrock operations and 3 of 11 for Bedrock Runtime) and say it needs a paid tier (Ultimate, per the docs page). Whether the student plan includes it is **unknown**.
- I found no sign it emulates Guardrails or `ApplyGuardrail`. One competitor's blog says it does not. Unverified.
- So it could check "my code makes a valid Converse call and reads the reply" but not the part this prototype is about: whether a Guardrail blocks an attack, or what AWS bills. That is why the tests use `MockBedrock`, which also needs no Docker, no account and no model download.
- This session could not pull Docker images (Docker Hub rate limit) or reach LocalStack's site, so nothing was run. If Andrew's student plan includes Bedrock, a later session on his machine can point `scripts/bedrock_smoke.py` at it for a free dry run of the real client code. Added to NEXT.md.

## Live attempt, Dec 16 (blocked, $0 spent)
Andrew approved one live smoke test without a Guardrail, with a $2 cap. Checked first, read only: Claude models are listed in the account, and the organization's service control policy denies `bedrock:ListGuardrails` and the invocation logging settings, so a Guardrail test and a log join were not possible. Prices were taken from the AWS Price List API and saved in `workbench/data/bedrock/models-live.json`. The first three Converse calls were refused with "Your account is currently being verified" (AWS says this normally takes under two hours). The batch stopped itself after three failures in a row, and no tokens were used, so the spend is $0. The run has to be repeated once the account is verified. Nothing from a real model has been seen yet.

## Run it for real (not done)
Needs your decision first. In order:
1. Enable model access for two models in the AWS console, then create the Guardrail (or apply the template after reading it).
2. `workbench/data/bedrock/models-live.json` has prices checked on Dec 16 and the US inference profile ids for Claude Haiku 5.5 and Sonnet 5.5. Check them again before relying on them. The prices in `models.json` are made up and are used only by the mock demo.
3. Install boto3 in a throwaway environment (it is not a dependency of this repo).
4. `BEDROCK_LIVE_OK=yes python scripts/bedrock_smoke.py --cap-usd 2 --region us-east-1 --calls 12 [--guardrail-id ... --guardrail-version ... | --no-guardrail-test-only]`. It refuses without the cap, the confirmation or dated prices. It is a finite batch: at most 50 calls, a timeout, a stop at the cap, and a stop after three failed calls in a row. With no Guardrail every draft is flagged "NO GUARDRAIL, TEST ONLY".

Andrew said a $2 cap would be fine. My rough guess for 20 calls is a few cents to well under a dollar, so $2 leaves room. That is a guess, not a quote, and he has not yet said yes to any live run.

## Known limits
- **Mock only.** Nothing here was run against Bedrock. Field names for the Converse call, the invocation log and the CloudFormation file come from my memory of AWS documentation and are marked to verify.
- **Masking is pattern and cue based.** Known misses, all tested: a lowercase name with no cue ("call jose garcia"), unusual address or ID formats, and anything written in another language. The residual scan over-flags on purpose (every flagged case goes to a person), and it only sees capitalized words. A real build would add a trained detector such as Amazon Comprehend PII (to verify) and keep the person in the loop. Bedrock Guardrails' own PII filter is a second layer, not a replacement.
- **Staff identity is a string the caller passes.** There is no sign-in here. In the web app the sign-in name would feed it.
- **The review log is in memory** and tamper-evident only. A real build would write it somewhere append-only.
- **The mock Guardrail is a toy.** It proves the gateway handles an intervention. It says nothing about what a real Guardrail catches.
- **Quality scores and prices are stand-ins.** Real scores would come from the hardship suite in ai-eval-harness run against the live model.
- **Token counts before the call are a rough estimate** (four characters a token), replaced by real usage after.
- **No sign-in or web page.** It is a library and a script, not part of the web app.
- **Not legal or compliance advice.** No mortgage servicing rule was checked against this design.
