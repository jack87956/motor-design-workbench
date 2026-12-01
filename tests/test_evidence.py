from tools.evidence import missing_evidence


def test_missing_nameplate_cannot_support_invented_star_delta_values():
    params = dict(mode="star_delta", power_kw=7.5, voltage_v=380, current_a=15.4, delta_voltage_v=380)
    text = "7.5 kW，供电 380 V，铭牌部分模糊，无法辨认接法及电流。"
    assert set(missing_evidence(params, text)) == {
        "铭牌线电流",
        "三角形额定电压",
        "六个绕组端子可引出",
        "负载允许降压启动",
    }
    params["current_a"] = 15.2
    assert not missing_evidence(
        params, text + "确认电机三角形额定 380 V、线电流 15.2 A、六端均可引出，负载允许降压启动。"
    )


def test_unit_and_decimal_formats():
    p = dict(mode="direct", power_kw=7.5, voltage_v=380, current_a=15.2)
    for text in ["7500 W 380伏 15.2安","7,5 kW 380 V 15.2 A"]:
        assert not missing_evidence(p, text)
    assert missing_evidence(p, "7,500 kW 380V 15.2 and") == ["额定输出功率","铭牌线电流"]


def test_terminal_wording():
    p = dict(mode="star_delta", power_kw=7.5, voltage_v=380, current_a=15.2, delta_voltage_v=380)
    assert not missing_evidence(p, "7.5kW 三角形额定380V 15.2A 六个出线端都已引出，负载适合星三角启动")


def test_retry_corrected_value(tmp_path):
    from test_design import Script, params
    from agent.loop import run_agent
    (tmp_path/"task.md").write_text("正反转。7.5 kW、380 V、15.2 A", encoding="utf8")
    folder, meta = run_agent(tmp_path, mock=Script([
        ("prepare_design",dict(params(),current_a=15.4)), ("prepare_design",params()),
        ("validate_design",{}), ("export_design_files",{"note":"教学"})]))
    assert meta["status"] == "complete"
    assert "请核对" in (folder/"trace.jsonl").read_text(encoding="utf8")


def test_evidence_extra_fields_report_exact_keys_and_schema_disallows_mode_plc(tmp_path):
    import pytest
    from agent.registry import schemas
    from tools.evidence import bind

    (tmp_path / "task.md").write_text("正反转 7.5kW 380V 15.2A", encoding="utf8")
    params = dict(
        mode="reverse",
        power_kw=7.5,
        voltage_v=380,
        current_a=15.2,
        evidence={
            "power_kw": {"file": "task.md", "quote": "7.5kW"},
            "voltage_v": {"file": "task.md", "quote": "380V"},
            "current_a": {"file": "task.md", "quote": "15.2A"},
            "mode": {"file": "task.md", "quote": "正反转"},
            "plc": {"file": "task.md", "quote": "FX2N"},
        },
    )
    with pytest.raises(ValueError) as exc_info:
        bind(params, {"task.md": "正反转 7.5kW 380V 15.2A"}, tmp_path)
    msg = str(exc_info.value)
    assert "引文字段与所用参数不一致" in msg
    assert "mode" in msg and "plc" in msg
    assert "power_kw" in msg and "voltage_v" in msg and "current_a" in msg

    prep = next(s["function"] for s in schemas() if s["function"]["name"] == "prepare_design")
    ev_schema = prep["parameters"]["properties"]["evidence"]
    assert ev_schema["additionalProperties"] is False
    assert "mode" not in ev_schema["properties"]
    assert "plc" not in ev_schema["properties"]
    assert {"power_kw", "voltage_v", "current_a"} <= set(ev_schema["properties"])
