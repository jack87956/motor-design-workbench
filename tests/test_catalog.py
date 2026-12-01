from test_design import params
from tools.design import CAT,build,relay_coverage


def test_coverage():
    gaps, overlaps = relay_coverage(CAT["relay"])
    assert (18,23) in gaps and (12,13) in overlaps


def test_order(monkeypatch):
    p = dict(params(),current_a=12.5)
    first = build(p)["bom"]
    monkeypatch.setitem(CAT,"relay",list(reversed(CAT["relay"])))
    assert build(p)["bom"] == first
    spec = next(r["规格"] for r in first if r["器件"] == "FR")
    assert "LRD21" in spec and "LRD16" in spec and "待核" in spec
