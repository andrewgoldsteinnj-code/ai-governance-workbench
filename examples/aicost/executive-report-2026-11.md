# AI cost and return, 2026-11

**Harborline Insurance (fictional).** Report date 2026-12-01. **All figures are synthetic sample data** (see docs/ai-cost-and-routing.md). Costs are in made-up dollars and are not real prices.

## Headline
- Total AI spend: **$7,478.48** across 12 billing lines.
- Governed (owner, tier and review date on file): $7,055.50 (94.3%).
- Unapproved (tag matches a rejected or open request): $230.00 (3.1%).
- Unowned (no tag, or a tag that matches nothing): $192.98 (2.6%).
- 3 of 6 value claims have a measurement behind them.

## Key risk indicators
| Indicator | Value | Amber at | Red at | Status | Rests on |
|---|---|---|---|---|---|
| Spend with no owner (shadow AI) | 2.6% | > 2.0% | >= 5.0% | AMBER | $192.98 of $7,478.48 total spend, 12 billing lines |
| Spend on tools that are rejected or not yet approved | 3.1% | > 0.0% | >= 1.0% | RED | $230.00 of $7,478.48 total spend |
| Spend on approved tools past their review date | 18.7% | > 0.0% | >= 10.0% | RED | $1,397.50 of $7,478.48 total spend, review dates compared with 2026-12-01 |
| Claimed value with no measurement behind it | 31.2% | > 25.0% | >= 50.0% | AMBER | $33,400.00 of $107,150.00 claimed, 6 claims |
| Measured value as a share of claimed value (measured claims only) | 51.5% | < 80.0% | < 50.0% | AMBER | 3 of 6 claims have a measurement |
| Spend on High tier tools | 68.6% | > 30.0% | >= 50.0% | RED | $5,130.00 of $7,478.48 total spend |

Thresholds are one practitioner's judgment (DECISIONS D13). One month of data, so there is no trend yet.

## Spend by use case
| Tool | Owner | Tier | Status | Review due | Cost | Outcomes | Cost per outcome | Claimed value | Measured value | Measured / claimed |
|---|---|---|---|---|---|---|---|---|---|---|
| SupportAssist (#4) | support.lead@example.test | High | approved | 2027-02-10 | $5,130.00 | 12,400 support tickets resolved | $0.41 | $62,000.00 | $31,000.00 | 50.0% |
| DraftDesk (#3) | claims.lead@example.test | Medium | approved | 2026-10-20 | $1,397.50 | 2,800 claim letters drafted | $0.50 | $21,000.00 | not measured | not measured |
| Clearpath Notes (#1) | ops.lead@example.test | Medium | conditional | 2027-09-14 | $460.00 | 3,100 meeting summaries | $0.15 | $9,300.00 | $4,650.00 | 50.0% |
| Scout (#2) | cs.lead@example.test | High | rejected | none | $230.00 | 2,300 customer emails sent | $0.10 | $6,900.00 | not measured | not measured |
| CodeHelper (#5) | it.lead@example.test | Low | approved | 2028-03-03 | $68.00 | 1,100 pull requests assisted | $0.06 | $5,500.00 | not measured | not measured |
| TicketTagger (#6) | it.lead@example.test | Low | approved | 2028-05-18 | $0.00 | 9,800 tickets tagged | $0.00 | $2,450.00 | $2,300.00 | 93.9% |

## Spend with no owner
| Team tag on the bill | Spend | Billing lines |
|---|---|---|
| marketing | $134.88 | 2 |
| finance | $51.25 | 1 |
| hr | $5.20 | 1 |
| (no tag) | $1.65 | 1 |

## Questions for owners
- #3 DraftDesk was due for review on 2026-10-20. Book it.
- #3 DraftDesk claims $21,000.00 of value with nothing measured. What would count as proof?
- #2 Scout was rejected in review but is still billing $230.00. Who turned it on?
- #5 CodeHelper claims $5,500.00 of value with nothing measured. What would count as proof?

Basis for every number: the billing export and value claims file named in the README, joined to the workbench inventory by request id. Value claims are the owners' own words until a measurement basis is filled in.

