from xml.etree import ElementTree as ET
from test_design import params
from tools.design import build
from tools.schematics import control_diagram, power_diagram


def test_current_model_drives_both_sheets():
    design = build(params())
    model = design["engineering"]
    model["terminals"][0]["label"] = "改版功能端"
    for sheet, draw in [("main",power_diagram),("control",control_diagram)]:
        root = ET.fromstring(draw(design))
        assert {g.get("data-part") for g in root.findall(".//*[@data-part]")} == {
            p["id"] for p in model["parts"] if p["sheet"] == sheet}
        assert {g.get("data-wire") for g in root.findall(".//*[@data-wire]")} == {
            w["id"] for w in model["wires"] if w["net"] in {n["id"] for n in model["nets"] if n["sheet"]==sheet}}
        if sheet=="main":
            assert "改版功能端" in list(root.itertext())
