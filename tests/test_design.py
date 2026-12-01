import json
from types import SimpleNamespace as NS
from xml.etree import ElementTree
import pytest
from agent.loop import run_agent
from agent.registry import SPECS
from tools.design import ROOT, build, validate_design
from tools.files import safe, export
from tools.knowledge import retrieve


def params(mode="reverse", plc="FX2N"):
    return dict(
        mode=mode,
        plc=plc,
        power_kw=7.5,
        voltage_v=380,
        current_a=15.2,
        efficiency=None,
        cos_phi=None,
        six_terminals=True,
        delta_voltage_v=380,
        reduced_start_ok=True,
        source="教学铭牌",
    )


@pytest.mark.parametrize("mode", ["direct", "reverse", "star_delta"])
@pytest.mark.parametrize("plc", ["FX2N", "S7-1200"])
def test_platform_export(tmp_path, mode, plc):
    d = build(params(mode, plc))
    v = validate_design(d)
    assert v["passed"] and d["current"] == 15.2
    export(tmp_path, d, v, "课程案例")
    svg = {"s": "http://www.w3.org/2000/svg"}
    main = ElementTree.parse(tmp_path / "main_circuit.svg")
    control = ElementTree.parse(tmp_path / "control_circuit.svg")
    main_labels = {node.text for node in main.findall(".//s:text", svg)}
    control_labels = {node.text for node in control.findall(".//s:text", svg)}
    assert {"L1", "L2", "L3", "PE", "QF", "FR"} <= main_labels
    assert {"SB0 停止常闭", "FR 过载常闭"} <= control_labels
    for row in d["io"]:
        address, device = row["地址"], row["器件"]
        if row["方向"] == "输出":
            assert device in main_labels and device in control_labels
            assert f"{address} · 驱动接口" in control_labels
        else:
            assert address in control_labels
    start_signal = "正转" if mode == "reverse" else "启动"
    assert f"SB1 · {start_signal}" in control_labels
    if mode == "reverse":
        assert len(d["io"]) == 7
        assert d["io"][-1]["地址"] == ("Y1" if plc == "FX2N" else "Q0.1")
        assert "LRD21" in str(d["bom"]) and "LC1D18" in str(d["bom"])
        assert "反转支路交换 L1 与 L3" in main_labels
        assert {"KMF 常闭", "KMR 常闭"} <= control_labels
    if mode == "star_delta":
        assert {"U1", "V1", "W1", "U2", "V2", "W2", "星点", "线路侧热继电器"} <= main_labels
        assert {"KMD 常闭", "KMY 常闭"} <= control_labels


@pytest.mark.parametrize("fault", ["protection", "interlock", "address", "range"])
def test_reject_fault(tmp_path, fault):
    d = build(params())
    v = validate_design(d)
    if fault == "protection":
        d["bom"].pop(0)
    if fault == "interlock":
        d["logic"].pop()
    if fault == "address":
        d["io"][1]["地址"] = d["io"][0]["地址"]
    if fault == "range":
        d["bom"][1]["规格"] = "3 A"
    assert not validate_design(d)["passed"]
    with pytest.raises(ValueError):
        export(tmp_path, d, v, "")


@pytest.mark.parametrize("name", ["/etc/x", "../x", "a/../../x", "~/x", "C:/x"])
def test_sandbox(tmp_path, name):
    with pytest.raises(ValueError):
        safe(tmp_path, name)


def test_inputs():
    p = params("star_delta")
    p["six_terminals"] = False
    with pytest.raises(ValueError):
        build(p)
    p = params()
    p.update(current_a=None, efficiency=0.85, cos_phi=0.85)
    assert 15 < build(p)["current"] < 16


def test_docs_knowledge():
    doc = (ROOT / "TOOLS.md").read_text(encoding="utf8")
    assert all("## " + name in doc for name in SPECS)
    assert any("过载" in hit["段落"] for hit in retrieve("过载保护"))


class Script:
    model = "test-fixture"

    def __init__(self, steps):
        self.steps = iter(steps)

    def chat(self, messages):
        name, args = next(self.steps)
        fn = NS(name=name, arguments=args if isinstance(args, str) else json.dumps(args))
        return NS(content=None, tool_calls=[NS(id=str(len(messages)), function=fn)])


def test_loop_recovery_versions(tmp_path):
    (tmp_path / "task.md").write_text("正反转，7.5 kW、380 V、15.2 A", encoding="utf8")
    steps = [
        ("prepare_design", "broken"),
        ("prepare_design", params()),
        ("export_design_files", {"note": "过早导出"}),
        ("validate_design", {}),
        ("export_design_files", {"note": "正反转"}),
    ]
    for _ in range(2):
        folder, m = run_agent(tmp_path, mock=Script(steps))
        assert m["status"] == "complete" and m["mode"] == "mock"
        assert '"error"' in (folder / "trace.jsonl").read_text(encoding="utf8")
    assert len(list((tmp_path / "output_mock").iterdir())) == 2
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("status", ["refused", "needs_input", "unsupported"])
def test_stop(tmp_path, status):
    (tmp_path / "task.md").write_text("任务", encoding="utf8")
    folder, m = run_agent(tmp_path, mock=Script([("finish", dict(status=status, message="原因"))]))
    assert m["status"] == status and not (folder / "bom.csv").exists()
