import pytest

from workbench import risk


@pytest.mark.parametrize("classes,autonomy,scope,tier", [
    (["public"], "none", "team", "Low"),
    (["internal"], "read", "department", "Low"),
    (["internal"], "read", "company", "Medium"),
    (["customer"], "none", "team", "Medium"),
    (["customer"], "none", "company", "High"),
    (["employee"], "write_with_approval", "company", "High"),
    (["public"], "autonomous", "team", "High"),
    (["regulated"], "none", "team", "High"),
    (["public", "regulated"], "none", "team", "High"),
])
def test_inherent_tier(classes, autonomy, scope, tier):
    assert risk.inherent_tier(classes, autonomy, scope) == tier


def test_combine_takes_the_higher_tier():
    assert risk.combine("Low", "High") == "High"
    assert risk.combine("High", "Low") == "High"
    assert risk.combine("Medium", "Medium") == "Medium"
    assert risk.combine("Medium", None) == "Medium"
