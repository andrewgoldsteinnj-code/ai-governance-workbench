# Friday scan

Thirty minutes every Friday on one question: what changed in AI law and AI risk, does it touch us, and who needs to know. The scan is a short note, not a news feed. If nothing changed, the note says so in one line.

Assumption: it runs Fridays at about 9 AM Eastern. No time was given, so that is a guess. Change it by asking.

## The three questions

1. **What changed?** One sentence per item, with the date and the source.
2. **Does it touch us?** Say which of our tools, vendors or tiers it could affect, or say it doesn't. "Us" here means a lender or servicer using AI tools like the ones in this workbench. That is an assumption, not a fact about any organization.
3. **Who needs to know?** A named role and what you want from them: decide, read, or nothing yet.

## Sources, in the order to trust them

Check these first. A law firm or vendor blog is a pointer to the primary text, not a replacement for it.

| Area | Primary source to read | Status in the last scan |
|---|---|---|
| EU AI Act | EUR-Lex (Regulation (EU) 2026/1744 and the AI Act text), the Commission's AI Act pages | Not reachable from the scanning session, so not read |
| Colorado | leg.colorado.gov, bill SB 26-189 and the Attorney General's rules page | Not reachable, not read |
| Bank model risk | federalreserve.gov, SR 26-2 | Not reachable, not read |
| GSE and mortgage | fhfa.gov advisory bulletins (AB 2022-02 and anything newer) | Not reachable, not read |
| US federal | congress.gov, whitehouse.gov, ftc.gov, occ.gov | Not tried |
| Frameworks | nist.gov (AI RMF and its profiles), owasp.org (GenAI and agentic lists), atlas.mitre.org | Not tried |
| States | Each state legislature and Attorney General site, plus the NY DFS site | Not tried |

To close the gap, allow these hosts in the session's network settings: `eur-lex.europa.eu`, `leg.colorado.gov`, `www.federalreserve.gov`, `www.fhfa.gov`. Until then every item below rests on secondary sources.

## Note format

> **AI scan, [date]**
> **Changed:** [item, date, source]
> **Touches us:** [yes or no, which tool or tier]
> **Tell:** [role], to [decide, read, or nothing yet]
> **Confidence:** primary text read, or secondary sources only
> **Check next week:** [one open question]

## Issue 1, 25 December 2026

Confidence for everything below: secondary sources only. The primary text was not read.

**1. EU AI Act, high-risk duties delayed.** The Digital Omnibus on AI is Regulation (EU) 2026/1744. Secondary sources say it was published on 24 July 2026 and applies from 27 July. Stand-alone high-risk systems (Annex III) move to 2 December 2027, and AI built into regulated products (Annex I) to 2 August 2028. Sources disagree on whether the transparency duties (Article 50) were moved or still applied from 2 August 2026. Touches us: only if a tool is sold or used in the EU, and no tool in the workbench is. Tell: your manager, to read. Sources: [Gibson Dunn](https://www.gibsondunn.com/eu-ai-act-omnibus-agreement-postponed-high-risk-deadlines-and-other-key-changes/), [Jones Walker](https://www.joneswalker.com/en/insights/blogs/ai-law-blog/yes-august-2-still-matters-the-eu-approved-a-high-risk-ai-delay-but-most-trans.html), [Cloud Security Alliance](https://labs.cloudsecurityalliance.org/research/csa-research-note-eu-ai-act-high-risk-deadline-omnibus-20260/).

**2. Colorado, replacement AI law starts 1 January 2027.** Secondary sources say SB 26-189 was signed on 14 May 2026, repealing and replacing SB 24-205, which never took effect. They say it moves away from duty of care and impact assessments toward disclosure and consumer rights for automated decisions, enforced by the Attorney General. They disagree on when the rules and enforcement start, and one says enforcement waits on a court case. Touches us: yes if a tool helps decide something about a Colorado consumer, for example credit or employment. Tell: legal or compliance, to read, before 1 January. Sources: [Elevate](https://elevateconsult.com/insights/colorado-ai-act/), [Arcus](https://arcusx.ai/blog/2026-05-04-colorado-ai-act.html), [AI Laws by State](https://www.ailawsbystate.com/blog/colorado-ai-act-explained).

**3. Bank model risk guidance leaves out generative and agentic AI.** Secondary sources say SR 26-2 was issued on 17 April 2026, replaces SR 11-7, and says in a footnote that generative and agentic AI are outside its scope, leaving banks to apply their own governance. Touches us: yes. Our LLM tools and agents have no model validation standard to point to, so the use case tiering and control checklist carry the load. Tell: model risk lead, to read. Sources: [Fiddler](https://www.fiddler.ai/blog/sr-26-2-model-risk-management-guidance), [CIMCON](https://cimcon.com/sr-26-2-regulates-your-models-not-your-ai-agents-what-banks-need-to-know/).

**4. FHFA AI bulletin, AB 2022-02.** Issued 10 February 2022 for Fannie Mae and Freddie Mac. It asks for a risk-based approach, with more care for higher-risk uses. Search results did not show whether it was replaced or updated since. Touches us: only for a team whose work touches those two. Tell: nobody yet. Check next week: the FHFA page for newer bulletins. Source: [FHFA](https://fhfa.gov/advisory-bulletin/ab-2022-02).

**5. Federal preemption and New York.** A 23 December outlook says no federal AI statute or preemption exists, and a March 2026 White House framework only recommends it. The same summaries say the FTC has proposed a policy statement on preemption and that the NY financial regulator opened a request for information on consumer-facing agentic AI, with comments due 16 February 2027. Those two are single-source and unconfirmed. Touches us: possibly, if a tool talks to customers. Tell: nobody yet. Sources: [National Law Review](https://natlawreview.com/article/ai-fintech-consumer-financial-services-and-small-business-finance-looking-ahead), [The Financial Brand](https://thefinancialbrand.com/news/banking-technology/federal-preemption-bank-artificial-intelligence-197794).

**Check next week:** read the four primary texts once the hosts are allowed, and fix anything above that they contradict.
