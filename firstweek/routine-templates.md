# Routine templates

Ten templates for the work that repeats: new requests, "can I use this tool?", chasing evidence, the risk log, the weekly note, the team check-in, indicators, access and vendor reviews, and the committee update. They are drafts for a person to edit and send. They are not approved wording from any organization.

## How to use these

- You send it, so you own it. Read the whole thing, change at least one line into your own words, and check every fact in the brackets.
- Never paste real customer, employee or borrower data, or a real contract, into an AI tool to get a draft. Use placeholders and fill them in yourself.
- Before using any of this in a real organization, check it against that organization's acceptable use policy and ask whoever owns it which AI tools are approved for drafting. Until then these are samples.
- Anything that is a decision, a risk acceptance or a legal question is not a template job. Use the [one-page memo](risk-memo.md) or escalate.

## Which kind of work is it

| Kind | Examples | What to do |
|---|---|---|
| Routine | The ten templates below | Use a template, spend your time on the facts |
| New but has a method | An unfamiliar use case, a vendor that added AI, testing whether a control works | Use the [tiering sheet](tiering-sheet.md), [vendor triage](vendor-triage.md) and [checklist](control-checklist.md). Write it up fresh |
| Figure it out | An AI incident, an agent doing something no policy covers, a new law with no owner | Escalate early. Tell your manager what you know and what you don't before you have an answer |

All names, vendors, addresses and numbers below are invented. Domains use the reserved `.example` name.

## 1. New request received

Use when: someone sends an AI use case. Send the same day.

> Subject: Got your AI request: [use case name]
>
> Hi [name],
>
> Thanks for sending this in. I have it as [use case name], owned by [owner]. I'll read it by [day] and come back with either a tier and next steps or a few questions.
>
> To save a round trip: if the intake form is missing answers to questions 5 or 6 (what data it sees, what it can do), I'll treat it as the higher level until we have them. Those two answers decide most of what happens next.
>
> [your name]

Check before sending: the owner is one named person, and the date you gave is one you can keep.

## 2. "Can I use this tool?"

Use when: someone asks about a tool and you have checked the approved list. Pick one.

**Approved, with conditions**

> Short answer: yes, for [use], with these limits. [Limit 1, for example no customer data]. [Limit 2]. If you want to use it for anything else, send me the intake form first.

**Not yet**

> Not yet. [Tool] isn't on the approved list, and I don't know enough about where it sends data to say it's fine. If you still want it, the next step is the intake form (it takes about ten minutes) and I'll triage it by [day]. Until then please don't put work data in it.

**No**

> No, not for this. The problem is [one plain reason, for example it keeps what you type and trains on it]. Here's what you can use instead: [approved tool]. If you think I've got it wrong, send me what you know and I'll look again.

Check before sending: the tool really is on, or off, the approved list as of today. Do not guess.

## 3. Chasing missing evidence

Use when: a control has no dated proof. First nudge, then a second.

**First**

> Hi [name], I'm still missing the evidence for [control], on [use case]. What I need is [exact item, for example the dated test of the off switch]. Can you send it by [date]? If it doesn't exist yet, tell me and I'll log it as a gap with an owner and a date, which is fine.

**Second (a week later)**

> Following up on [control] for [use case]. It's still open and the review is due [date]. If I don't have it by [date], I'll mark it as a gap in the memo and name you as owner. Let me know if someone else should have this one.

Check before sending: you named the exact item. "More documentation" gets nothing back.

## 4. Risk log entry and follow-ups

One row per open item. Keep it to a single line each.

| # | Use case | Risk or gap | Tier | Owner | Due | Status |
|---|---|---|---|---|---|---|
| 1 | Mailroom Helper (sample) | Off switch never tested | Medium | A made-up ops manager | Sample date | Open |
| 2 | Mailroom Helper (sample) | Vendor keeps prompts, no contract clause | Medium | A made-up buyer | Sample date | Open |

Follow-up list at the end of each week:

> Follow-ups from this week
> - [Item]: waiting on [name], due [date]
> - [Item]: I owe [what], by [date]
> - Overdue: [item], [days] days, [what happens next]

Check before sending: every row has one owner and one date. A row with no date is a wish.

## 5. Weekly status note

> Subject: AI risk, week of [date]
>
> **Done:** [two or three things, with numbers, for example "triaged 6 requests, 4 Low, 2 Medium"].
> **In progress:** [what, and when it lands].
> **Stuck:** [what, why, what would unblock it]. Skip this line if nothing is.
> **Need from you:** [one decision or one name, or "nothing this week"].
> **Next week:** [two things].

Check before sending: "Stuck" is honest. The note is only useful if the bad news is in it.

## 6. Team check-in

Fifteen minutes. Send the agenda the day before.

> 1. Anything blocked? (2 min, one line each)
> 2. New requests and their tiers (4 min)
> 3. Overdue evidence and who's chasing (4 min)
> 4. One thing we learned or got wrong this week (3 min)
> 5. Who's out and who's covering (2 min)
>
> Actions get written in the risk log before we hang up.

## 7. Monthly risk indicators note

Use the numbers from the workbench `/kri` page or your own tracker. Say which one. The thresholds in the workbench (DECISIONS D13) are judgment values, not tested against real reviews, so say that too if you use them.

> Subject: AI risk indicators, [month]
>
> Source: [tracker or workbench, date pulled].
>
> | Indicator | This month | Last month | Status |
> |---|---|---|---|
> | Approved AI tools | [n] | [n] | n/a |
> | Open requests older than 14 days | [n] | [n] | [green, amber or red] |
> | Reviews overdue | [n] | [n] | [status] |
> | Reviews due in the next 30 days | [n] | [n] | [status] |
> | High tier tools with no exit plan | [n] | [n] | [status] |
>
> What changed and why: [two sentences].
> What I'm doing about the red or amber items: [one line each, with owner and date].
> Not measured: [for example "no data on how often people override the tool"].

Check before sending: "last month" comes from a saved copy. The workbench shows the state now, not a history (D13), so keep your own record.

## 8. Access review note

> Subject: Access review, [system or AI tool], [date]
>
> Reviewed: [who has access, how many people, where the list came from, date].
> Findings: [n] accounts with no activity in [90] days, [n] with more access than the role needs, [n] shared or personal accounts used by a tool or agent.
> Actions: [remove, reduce, or confirm], owner [name], due [date].
> Not checked: [for example "service accounts, which IT owns"].
> Reviewer: [name]. Second person to confirm: [name, if the tool is High tier].

Check before sending: the list you reviewed is the system's own export, not someone's memory of it.

## 9. Vendor review note

For a vendor that added AI to a product you already use. Start with the twelve [triage questions](vendor-triage.md), then decide whether the full questionnaire is needed.

> Subject: [Vendor], new AI feature, first look
>
> What changed: [feature, date it appeared, whether it's on by default].
> Our data it sees: [which fields, from the vendor's own docs].
> Hard stops from triage: [none, or list]. Answers still missing: [list], asked on [date].
> Tier for this use: [tier and why, one line].
> My recommendation: [leave it off, turn it on for [team] with limits, or hold until the vendor answers]. The reason: [one sentence].
> Not reviewed: [for example "contract, security report"].

Check before sending: you wrote "from the vendor's own docs" only if that's where it came from. Say when you are guessing.

## 10. Committee update

Short enough to read aloud in three minutes.

> **AI risk update, [date]**
>
> 1. Where we are: [n] approved tools, [n] under review, [n] declined this quarter.
> 2. What needs a decision today: [one item, with your recommendation and the one reason].
> 3. What got worse: [one or two items, plainly].
> 4. What's coming: [laws, deadlines or reviews in the next 90 days, from the [Friday scan](friday-scan.md)].
> 5. What I can't tell you yet: [one item, and when you will know].

Check before sending: item 2 is one decision, not a list. If there are three, the committee will decide none.
