from test_design import params
from tools import design


def rules(d):
    return {r["id"]: r for r in design.validate_design(d)["rules"]}


def test_bad_selection(monkeypatch):
    original = design.select_components
    def faulty(p, current, io):
        rows = original(p, current, io)
        rows[1]["规格"] = design.CAT["contactor"][0]["spec"]
        return rows
    monkeypatch.setattr(design, "select_components", faulty)
    d = design.build(params())
    assert rules(d)["rating.KMF"]["status"] == "fail"
    assert not design.validate_design(d)["passed"]


def test_relay_and_site():
    d = design.build(params())
    assert rules(d)["coordination"]["status"] == "pending"
    fr = next(row for row in d["bom_numeric"] if row["tag"] == "FR")
    fr["setting_a"] = 50
    assert rules(d)["relay"]["status"] == "fail"
    fr["setting_a"] = None
    assert rules(d)["relay"]["status"] == "pending"
