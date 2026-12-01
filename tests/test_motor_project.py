import pytest
from test_design import params
from tools.design import build, validate_design
from tools.motor_project import check_project


@pytest.mark.parametrize("mode",["direct","reverse"])
def test_projects(mode):
    d = build(params(mode))
    assert not check_project(d["engineering"],d["ir"])
    assert all(p["manufacturer_terminal"] is None for p in d["engineering"]["terminals"])


@pytest.mark.parametrize("fault",["delete_pin","wrong_mapping","no_interlock","bypass","dangling"])
def test_corrupt(fault):
    d=build(params())
    m=d["engineering"]
    if fault=="delete_pin": m["terminals"].pop()
    if fault=="wrong_mapping": m["bindings"][-1]["address"]="Y77"
    if fault=="no_interlock": m["interlocks"].clear()
    if fault=="bypass":
        w=next(w for w in m["wires"] if w["net"]=="command.Y0")
        w["a"]="PLC/Y0/out"
    if fault=="dangling": m["devices"]=[v for v in m["devices"] if v["id"]!="KMF"]
    assert check_project(m,d["ir"])
    assert not validate_design(d)["passed"]
