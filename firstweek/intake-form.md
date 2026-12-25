# AI use case intake form

For the business owner. Plain answers are fine. If you do not know, write "not sure" and the reviewer will help. This is not a request to approve anything yet.

Use case name:
Owner (one named person):
Date:

## About the use case
1. **What problem does it solve, in one or two sentences?**
2. **Who uses it?** One team, one department, or the whole company. Say how many people.
3. **Is it built by us, bought from a vendor, or a feature inside a tool we already use?** If bought, name the vendor.
4. **What would happen if we did not do this?** (This tells the reviewer how much weight to put on speed.)

## What it can touch
5. **What is the most sensitive data it will see?** Pick the highest: public, internal business, customer or employee, regulated (payment cards, health records, government IDs). If it sees customer data, say which fields.
6. **What can it do?** Pick one: answers questions only; reads company files or systems; takes actions with a person approving each one; takes actions on its own.
7. **Does it read text from outside the company?** Email, web pages, uploaded files, customer messages. (Text from outside can contain hidden instructions.)
8. **Can it send, pay, change or delete anything outside the tool?**

## Who decides and who is accountable
9. **Does it affect a decision about a person?** For example a borrower, a customer, a job applicant. If yes, who reviews the output before it is used?
10. **Who can turn it off today, and how fast?**

## For the reviewer
- Intake received:
- Questions 5, 6 and 2 give the tier. See [tiering-sheet.md](tiering-sheet.md).
- Questions 7 and 8 do not change the tier. They decide which controls from [control-checklist.md](control-checklist.md) are urgent.
- Missing or "not sure" answers on 5 or 6 are treated as the higher level until answered.
