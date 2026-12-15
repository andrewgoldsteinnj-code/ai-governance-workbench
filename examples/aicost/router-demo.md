| Request | Tier | Outcome | Model | Est. cost | Reason |
|---|---|---|---|---|---|
| Low tier, ordinary request | Low | ROUTE | local-small | $0.0000 | Cheapest of 5 model(s) that clear the Low tier bar of 60. |
| Medium tier | Medium | ROUTE | cloud-mid | $0.0092 | Cheapest of 2 model(s) that clear the Medium tier bar of 75. |
| Same Medium use case again (its $0.01 cap) | Medium | REFUSE | none | $0.0000 | This use case's monthly cap is reached. |
| High tier | High | ROUTE | cloud-large | $0.0290 | Cheapest of 1 model(s) that clear the High tier bar of 90. |
| High tier, caller asks for quality 97 | High | HUMAN | none | $0.0000 | No model is approved for High tier and scores at least 97. |
| High tier, the only approved model is switched off | High | HUMAN | none | $0.0000 | No model is approved for High tier and scores at least 90. |
| Low tier, caller asks for quality 10 (cannot lower the bar) | Low | ROUTE | local-small | $0.0000 | Cheapest of 5 model(s) that clear the Low tier bar of 60. |
| Rejected tool | High | REFUSE | none | $0.0000 | Use case is rejected, not approved. |
| Review overdue | Medium | HUMAN | none | $0.0000 | Review was due 2026-10-20. A person must confirm the use case still stands. |
| Not in the inventory | - | REFUSE | none | $0.0000 | Not in the AI inventory. |

Model calls made: 4. That is one per ROUTE row (4). HUMAN and REFUSE rows made no call.

