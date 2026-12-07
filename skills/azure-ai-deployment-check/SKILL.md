---
name: azure-ai-deployment-check
description: Read-only check of an Azure AI deployment (an Azure OpenAI or Foundry account and its model deployments) against the workbench's vendor questionnaire. Use when someone asks whether an Azure AI deployment is ready for approval, or wants answers for the workbench.
---

# Azure AI deployment check

Reads the settings of one Azure AI account and turns what it finds into draft answers for the workbench's 34-question vendor questionnaire (`workbench/data/questions.csv`). It reports what the settings show. It does not approve anything. A reviewer makes the decision in the workbench.

Built with Claude Code, reviewed by Andrew Goldstein. Not yet run against a real AI deployment. The commands below were checked against Microsoft's documentation, not run.

## Rules for this skill
- Read only. Run `show`, `list` and `get` commands. Never run create, update, delete, set, `keys list` or anything that prints a key or token. If a command output contains a secret, stop and say so without repeating it.
- Confirm the subscription with the user before the first command (`az account show`), and use only the resource group and account name they give you.
- Write answers as the workbench expects: `yes`, `partial`, `no`, `unknown` or `na`. A `yes` is the lower-risk answer.
- A setting you could not read is `unknown`, never `no`. An empty field from the CLI is `unknown` unless Microsoft's docs say what empty means (they do for `versionUpgradeOption`, see M5).
- The workbench scores `unknown` like `no`, and a hard stop question (D1, S4, T2, L1, L3) fires on anything short of a full `yes`. Say this to the user whenever one of those is not `yes`.
- Never answer a question from memory about what Microsoft does. Contract and platform questions are `unknown` until someone reads the contract or Microsoft's documentation and gives you the source.
- No em dashes, no filler, no scores or approvals of your own.

## Step 1: ask what only a person knows
The intake form sets the tier from three answers. Azure cannot tell you these, so ask:
1. What kinds of data will the deployment see (public, internal, customer, employee, regulated)?
2. What can it do (answers only, reads, acts with approval, acts alone)?
3. Who will use it (a team or the whole company)?

Pass these on as the intake answers. Do not guess them.

## Step 2: read the account
```
az account show --query "{name:name, id:id}" -o json
az cognitiveservices account show -g <rg> -n <account> --query "{kind:kind, sku:sku.name, location:location, identity:identity.type, publicNetworkAccess:properties.publicNetworkAccess, disableLocalAuth:properties.disableLocalAuth, networkDefault:properties.networkAcls.defaultAction, ipRules:length(properties.networkAcls.ipRules), privateEndpoints:properties.privateEndpointConnections[].name, encryption:properties.encryption, storedCompletionsDisabled:properties.storedCompletionsDisabled, restrictOutbound:properties.restrictOutboundNetworkAccess}" -o json
az cognitiveservices account deployment list -g <rg> -n <account> -o json
az monitor diagnostic-settings list --resource <account resource id> -o json
az role assignment list --scope <account resource id> --query "[].{who:principalName, type:principalType, role:roleDefinitionName}" -o json
```
The account field names are from the Microsoft.CognitiveServices ARM reference, and the meaning of `versionUpgradeOption` and the SKU names is from Microsoft's "Working with models" and "Deployment types" pages. `properties.raiPolicyName` was not checked, so report it only if it comes back with a value, and do not treat a content filter as a prompt injection defense.

## Step 3: what the settings can answer
Only these questions have evidence on the Azure side. Everything else is `unknown`.

| ID | Read this | `yes` when | Otherwise |
|---|---|---|---|
| D3 | `location` and each deployment's `sku.name` | Never `yes` from the resource: the question also asks for every subprocessor, which the settings do not show | `partial` if every deployment is regional or data zone (SKU names such as `Standard`, `DataZoneStandard`), because Microsoft's deployment types page says processing stays in the region or data zone. `no` if any deployment is a `Global` SKU, since prompts and responses may be processed in any geography. Put the region and SKUs in the note |
| D4 | `encryption` | A customer-managed key is configured | `partial` for Microsoft-managed keys, since data is encrypted but the key is not yours |
| M1 | deployment `model.format`, `model.name`, `model.version` | Every deployment is listed with provider, model and version | `partial` if any field is missing |
| M5 | deployment `versionUpgradeOption` | It is `NoAutoUpgrade`, so the version never changes by itself (the deployment stops working at the retirement date) | `partial` if it is empty or `OnceCurrentVersionExpired`, which Microsoft's docs treat as the same thing: the version changes only at retirement. `no` if it is `OnceNewDefaultVersionAvailable` |
| T2 | `disableLocalAuth` and the role assignments | `disableLocalAuth` is true and access goes only to named people or groups, with no broad Owner or Contributor on the scope | `partial` if keys are still on or roles are wide, `no` if both |
| T4 | `identity`, role assignment principal types | Callers are managed identities or service principals, one per app, and keys are off | `partial` if keys are on, `no` if people share one account |
| L1 | diagnostic settings categories | A setting sends the request and audit categories to a destination you can read | `partial` at best: platform logs do not show your app's tool calls with arguments. `no` if there is no diagnostic setting |
| L2 | diagnostic destination and retention | There is a destination you control with a stated retention, and an export path | `partial` if retention is unset, `no` if there is none |
| D2 | `storedCompletionsDisabled`, diagnostic retention | Stored completions are off and log retention is set | `partial` if only one holds |

Add a short note to every answer with the command and the value you read, so the reviewer can check it.

## Step 4: report
Give the user one table with these columns: ID, answer, note (command and value). Under it list:
- Hard stops not at `yes`, by ID, and what would move each to `yes`.
- The intake answers you were given.
- Everything left `unknown` because it needs a contract or Microsoft's documentation (D1, D5, M2, S1, S4, L3 and the rest), with who could supply it.
- One line saying this is a draft for a reviewer and nothing here is an approval.

Do not enter the answers into the workbench yourself. Give them to the person who will.

## Known limits
- Covers an Azure AI account and its deployments. It does not look at the application built on top, its prompts, its agents or its data stores, so autonomy and tool permissions (T1, T3, T5) stay `unknown`.
- Reads configuration, not behavior. Nothing here tests prompt injection, accuracy or bias (S2, M3, M4).
- The questionnaire was written for a vendor. For an in-house deployment, "you" means the team that runs it, and the platform provider's own commitments are a separate set of answers.
- Command output can change between CLI versions. If a field is missing, say `unknown`.
