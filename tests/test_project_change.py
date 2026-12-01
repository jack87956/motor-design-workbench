import json
from xml.etree import ElementTree as ET
import pytest
from test_design import params
from tools.design import build,validate_design
from tools.files import export,dump
from tools.project_change import revise
from tools.project_audit import rows,inspect


@pytest.fixture
def source(tmp_path):
    folder = tmp_path/"v1"
    folder.mkdir()
    d = build(params())
    export(folder,d,validate_design(d),"原版")
    return folder, d["engineering"]


def test_change_terminal_and_connection(source,tmp_path):
    folder,m = source
    pin = next(p for p in m["terminals"] if p["id"]=="KMF/L1/in")
    pin["label"] = "FWD.入口甲"
    wire = next(w for w in m["wires"] if w["id"]=="branch.L1/w2")
    wire["a"] = pin["id"]
    edited, new = tmp_path/"edit.json",tmp_path/"v2"
    dump(edited,m)
    diff = revise(folder,edited,new)
    assert diff["revision"]!=diff["parent_revision"]
    assert pin["id"] in diff["changes"]["terminals"]
    assert "KMF" in diff["review_objects"]["devices"]
    row = next(r for r in rows(new/"wiring.csv") if r["wire"]==wire["id"])
    assert row["a"]==pin["id"] and row["a_label"]==pin["label"]
    svg = ET.parse(new/"main_circuit.svg")
    assert pin["label"] in list(svg.getroot().itertext())
    assert svg.find(".//*[@data-wire='branch.L1/w2']").get("data-a")==pin["id"]
    assert not inspect(new) and not inspect(folder)
    (new/"main_circuit.svg").write_bytes((folder/"main_circuit.svg").read_bytes())
    assert inspect(new)


def test_broken_edit_never_published(source,tmp_path):
    folder,m = source
    missing = m["terminals"].pop()["id"]
    edited = tmp_path/"bad.json"
    dump(edited,m)
    with pytest.raises(ValueError,match=missing):
        revise(folder,edited,tmp_path/"v2")
    assert not (tmp_path/"v2").exists() and not inspect(folder)


def test_insert_remove_terminal_block(source,tmp_path):
    folder,m = source
    original = json.loads((folder/"design_model.json").read_text(encoding="utf8"))
    m["devices"].append(dict(id="XT",label="试验端子排",bom=dict(器件="XT",数量=1,规格="型号待核",依据="工程变更")))
    m["parts"].append(dict(id="XT/link",device="XT",sheet="main",kind="terminal_link",label="导通端子"))
    for pin in ("a","b"):
        m["terminals"].append(dict(id="XT/"+pin,part="XT/link",label=pin))
    wire = next(w for w in m["wires"] if w["net"]=="motor.L1")
    end = wire["b"]
    wire["b"]="XT/a"
    m["nets"].append(dict(id="extension",sheet="main"))
    m["wires"].append(dict(id="extension/1",net="extension",a="XT/b",b=end))
    edit = tmp_path/"change.json"
    dump(edit,m)
    new = tmp_path/"added"
    revise(folder,edit,new)
    assert any(r["器件"]=="XT" for r in rows(new/"bom.csv"))
    assert "导通端子" in list(ET.parse(new/"main_circuit.svg").getroot().itertext())
    dump(edit,original["engineering"])
    removed = tmp_path/"removed"
    revise(new,edit,removed)
    assert not inspect(removed) and all(r["器件"]!="XT" for r in rows(removed/"bom.csv"))


def test_valid_references_wrong_phase(source):
    from tools.motor_project import check_project
    folder,m = source
    ir = json.loads((folder/"design_model.json").read_text(encoding="utf8"))["ir"]
    a,b = [next(w for w in m["wires"] if w["id"]==key) for key in ("load.1/w2","load.3/w2")]
    a["b"],b["b"]=b["b"],a["b"]
    assert any("相序" in e for e in check_project(m,ir))


def test_vendor_label_needs_source_and_propagates(source,tmp_path):
    folder,m = source
    pin = next(p for p in m["terminals"] if p["id"]=="KMF/coil/in")
    pin["manufacturer_terminal"]="TEST-PIN"
    edit, new = tmp_path/"model.json", tmp_path/"new"
    dump(edit,m)
    with pytest.raises(ValueError,match="厂家端号"):
        revise(folder,edit,new)
    pin.update(source="测试夹具文档",conditions="仅验证资料字段传递")
    dump(edit,m)
    revise(folder,edit,new)
    assert "TEST-PIN（资料待核）" in (new/"control_circuit.svg").read_text(encoding="utf8")
    assert "TEST-PIN（资料待核）" in (new/"wiring.csv").read_text(encoding="utf-8-sig")
