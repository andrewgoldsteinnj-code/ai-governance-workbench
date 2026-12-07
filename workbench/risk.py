"""Inherent risk tier from the intake form, and how it combines with the vendor score.

The rules are small on purpose, so they can be explained in one sentence and
changed in one place (DECISIONS D2).
"""
from __future__ import annotations

DATA_CLASSES = {"public": 0, "internal": 1, "customer": 2, "employee": 2, "regulated": 3}
AUTONOMY = {"none": 0, "read": 1, "write_with_approval": 2, "autonomous": 3}
SCOPE = {"team": 0, "department": 0, "company": 1}
TIERS = ("Low", "Medium", "High")
# Months until a tool must be reviewed again, by final tier.
REVIEW_MONTHS = {"Low": 24, "Medium": 12, "High": 6}

LABELS = {
    "data": {
        "public": "Public information only",
        "internal": "Internal business information",
        "customer": "Customer information",
        "employee": "Employee information (HR, pay, health)",
        "regulated": "Regulated data (payment cards, health records, government IDs)",
    },
    "autonomy": {
        "none": "Answers questions only",
        "read": "Reads company files or systems",
        "write_with_approval": "Takes actions, with a person approving each one",
        "autonomous": "Takes actions on its own",
    },
    "scope": {
        "team": "One team",
        "department": "One department",
        "company": "The whole company",
    },
}


def inherent_tier(data_classes: list[str], autonomy: str, scope: str) -> str:
    """Highest data class or autonomy level sets the base; company-wide use adds one."""
    data = max((DATA_CLASSES[c] for c in data_classes), default=0)
    points = max(data, AUTONOMY[autonomy]) + SCOPE[scope]
    if points <= 1:
        return "Low"
    return "Medium" if points == 2 else "High"


def combine(inherent: str, vendor: str | None) -> str:
    """The final tier is the higher of the two. No vendor score yet means inherent only."""
    if vendor is None:
        return inherent
    return TIERS[max(TIERS.index(inherent), TIERS.index(vendor))]
