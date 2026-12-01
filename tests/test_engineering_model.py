import json
import pytest
from tools.engineering import empty_model, load_model, revision, validate


def fixture():
    m = empty_model()
    for key in ("A","B","C"):
        m["devices"].append(dict(id=key,label=key))
        m["parts"].append(dict(id=key,device=key,sheet="main",kind="port",label=key))
        m["terminals"].append(dict(id=key,part=key,label="功能端"))
    m["nets"].append(dict(id="N",sheet="main"))
    for key in ("B","C"):
        m["wires"].append(dict(id=key,net="N",a="A",b=key))
    return m


def test_round_trip():
    m = fixture()
    assert load_model(json.dumps(m)) == m
    rev = revision(m)
    m["terminals"][0]["label"] = "新功能端"
    assert revision(m) != rev


@pytest.mark.parametrize("fault,location", [("duplicate","devices/A"), ("dangling","B"),("short","C"),("self","B"),("mapping","bind")])
def test_locatable_errors(fault,location):
    m = fixture()
    if fault == "duplicate": m["devices"].append(m["devices"][0])
    if fault == "dangling": m["terminals"].pop(1)
    if fault == "short":
        m["nets"].append(dict(id="other",sheet="main"))
        m["wires"][1]["net"]="other"
    if fault == "self": m["wires"][0]["b"]="A"
    if fault == "mapping":
        m["bindings"].append(dict(id="bind", device="A", part="B",interface="C",signal="cmd",address="X0",direction="输入"))
    assert any(location in e for e in validate(m))
