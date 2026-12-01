import json

import pytest

from tools.control_export import export_control_deliverables, inspect_control_deliverables
from tools.control_verify import verify_spec
from tools.fx2n_stage3 import allocate_fx2n_map
from tools.pack_drafting import freeze_property_pack
from tools.spec_to_project import synthesize_project_from_spec


SUPPLY = "教学装置采用 24 V DC 电源。"


def _case(device, kind):
    pack = {
        "schema_version": 1,
        "pack_id": "discrete_test",
        "title": "离散设备组合",
        "required_inputs": ["REQUEST", "ENABLE"],
        "required_outputs": ["ACTUATE", "SIGNAL"],
        "hardware": {
            "profile": "dc24_discrete",
            "supply_evidence": {"file": "task.md", "quote": SUPPLY},
            "inputs": [
                {"signal": "REQUEST", "device": "S1", "label": "请求开关", "contact": "no"},
                {"signal": "ENABLE", "device": "S2", "label": "使能开关", "contact": "nc"},
            ],
            "outputs": [
                {"signal": "ACTUATE", "device": device, "label": "受控设备", "kind": kind,
                 "cutoff_inputs": ["ENABLE"]},
                {"signal": "SIGNAL", "device": "HA3", "label": "报警指示", "kind": "alarm", "cutoff_inputs": []},
            ],
        },
        "requirements": [
            {"id": "ON_REQUEST", "criticality": "safety", "quote": "没有请求时不得动作。",
             "property_ids": ["REQUEST_ONLY"]},
            {"id": "MUST_RUN", "criticality": "functional", "quote": "设备可通电。",
             "property_ids": ["CAN_ACTUATE"]},
        ],
        "properties": [
            {"id": "REQUEST_ONLY", "kind": "safety",
             "expr": {"implies": [{"output": "ACTUATE"}, {"input": "REQUEST"}]}},
            {"id": "CAN_ACTUATE", "kind": "reachability", "target": {"output": "ACTUATE"}},
        ],
    }
    spec = {
        "schema_version": 1,
        "name": "通用离散装置",
        "inputs": ["REQUEST", "ENABLE"],
        "outputs": ["ACTUATE", "SIGNAL"],
        "initial_state": "IDLE",
        "states": [
            {"id": "IDLE", "outputs": []},
            {"id": "ACTIVE", "outputs": ["ACTUATE", "SIGNAL"]},
            {"id": "SIGNAL_ONLY", "outputs": ["SIGNAL"]},
        ],
        "transitions": [
            {"id": "active", "from": "*", "to": "ACTIVE", "priority": 0,
             "guard": {"all_true": ["REQUEST", "ENABLE"]}},
            {"id": "signal", "from": "*", "to": "SIGNAL_ONLY", "priority": 1, "guard": {"all_true": ["REQUEST"]}},
            {"id": "idle", "from": "*", "to": "IDLE", "priority": 2, "guard": {"all_false": ["REQUEST"]}},
        ],
    }
    return pack, spec


@pytest.mark.parametrize(("device", "kind"), [("YV7", "solenoid"), ("HL8", "indicator")])
def test_dc24_exports_audited_device_branches(tmp_path, device, kind):
    draft, spec = _case(device, kind)
    (tmp_path / "task.md").write_text(SUPPLY, encoding="utf8")
    pack = freeze_property_pack(draft, tmp_path)["pack"]
    report = verify_spec(spec, pack)
    assert report["passed"], report
    export_control_deliverables(tmp_path, spec, pack, report, [])
    assert inspect_control_deliverables(tmp_path) == []
    model = json.loads((tmp_path / "engineering_model.json").read_text(encoding="utf8"))
    assert [b["device"] for b in model["load_branches"]] == [device, "HA3"]
    assert model["interlocks"] == []
    assert any(p["id"] == "S2/cut_Y0" and p["kind"] == "nc" for p in model["parts"])
    assert all(p["id"] != "S2/cut_Y1" for p in model["parts"])
    assert f'data-part="{device}/load"' in (tmp_path / "main_circuit.svg").read_text(encoding="utf8")
    assert f"KA1 → {device}" in (tmp_path / "io_table.csv").read_text(encoding="utf-8-sig")

    # Even without relying on the file hashes the audit rejects a modified wiring table.
    wiring = tmp_path / "wiring.csv"
    wiring.write_text(wiring.read_text(encoding="utf-8-sig").replace(f"{device}/load", "ZZ/unknown"), encoding="utf8")
    assert "wiring.csv 与冻结工程模型不符" in inspect_control_deliverables(tmp_path, verify_manifest=False)


def test_hardware_constraints_block_wrong_commands_and_unbound_signals():
    pack, spec = _case("K5", "relay")
    spec["transitions"][0]["guard"]["all_true"].remove("ENABLE")
    result = verify_spec(spec, pack)
    assert not result["passed"]
    failure, = [p for p in result["property_results"] if not p["passed"]]
    assert failure["id"] == "HW-CUTOFF-ACTUATE"
    assert failure["counterexample"][-1]["inputs"] == ["REQUEST"]
    spec["outputs"].append("UNREVIEWED")
    assert verify_spec(spec, pack)["reason_codes"] == ["interface_mismatch"]
    with pytest.raises(ValueError, match="缺少可用的硬件定义"):
        synthesize_project_from_spec(spec)


def test_freeze_rejects_missing_evidence_and_wrong_contact(tmp_path):
    pack, _ = _case("HA8", "alarm")
    (tmp_path / "task.md").write_text("教学装置采用 12 V DC 电源。", encoding="utf8")
    with pytest.raises(ValueError, match="电源引文"):
        freeze_property_pack(pack, tmp_path)
    pack["hardware"]["outputs"][0]["cutoff_inputs"] = ["REQUEST"]
    with pytest.raises(ValueError, match="已声明常闭输入"):
        freeze_property_pack(pack, tmp_path)
    assert not (tmp_path / "materials" / "frozen_pack.json").exists()


def test_initial_property_is_separate_from_normal_scan_safety(tmp_path):
    pack, spec = _case("YV7", "solenoid")
    pack["properties"].append({"id": "START_OFF", "kind": "initial", "expr": {"all_outputs_off": True}})
    (tmp_path / "task.md").write_text(SUPPLY, encoding="utf8")
    pack = freeze_property_pack(pack, tmp_path)["pack"]
    assert verify_spec(spec, pack)["passed"]

    spec["initial_state"] = "SIGNAL_ONLY"
    report = verify_spec(spec, pack)
    assert not report["passed"]
    failed, = [item for item in report["property_results"] if not item["passed"]]
    assert failed["id"] == "START_OFF"
    assert failed["counterexample"][0]["step"] == 0


def test_fx2n_discrete_io_uses_octal_after_the_eighth_point():
    _, spec = _case("YV7", "solenoid")
    spec["inputs"].extend(f"INPUT{i}" for i in range(2, 9))
    spec["outputs"].extend(f"OUTPUT{i}" for i in range(2, 9))
    addresses = allocate_fx2n_map(spec)
    assert (addresses["inputs"]["INPUT7"], addresses["inputs"]["INPUT8"]) == ("X7", "X10")
    assert (addresses["outputs"]["OUTPUT7"], addresses["outputs"]["OUTPUT8"]) == ("Y7", "Y10")
