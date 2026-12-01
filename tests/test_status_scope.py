from test_design import Script, params
from agent.loop import run_agent


def test_complete_scope(tmp_path):
    (tmp_path/"task.md").write_text("正反转 7.5 kW 380 V 15.2 A", encoding="utf8")
    folder, meta = run_agent(tmp_path, mock=Script([("prepare_design", params()),
        ("validate_design", {}), ("export_design_files", {"note":"教学"})]))
    assert meta["verification"]["verified"] and meta["verification"]["pending"]
    assert not meta["verification"]["failed"]
    assert "工程设计初稿生成完成｜未完成工程验收" in (folder/"design_report.md").read_text(encoding="utf8")
    stages = meta["verification"]["stages"]
    assert stages["draft"] and stages["checked"]
    assert stages["externally_verified"] is False and stages["approved"] is False
