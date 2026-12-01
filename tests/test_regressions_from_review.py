import pytest
from test_design import params
from agent.registry import Registry
from tools.design import build, validate_design


def registry(tmp_path, current=15.2):
    (tmp_path / "task.md").write_text(
        f"三相电机正反转，互锁、停稳换向。同工况额定输出7.5 kW、线电压380 V、线电流{current} A。",
        encoding="utf8")
    folder = tmp_path / "new"
    folder.mkdir()
    return Registry(tmp_path, folder)


def test_wrong_template(tmp_path):
    reg = registry(tmp_path)
    with pytest.raises(ValueError, match="模板"):
        reg.execute("prepare_design", params("direct"))
    assert reg.design is None and not list(reg.folder.iterdir())


def test_impossible_plate(tmp_path):
    reg = registry(tmp_path, 2)
    history = tmp_path / "old.md"
    history.write_text("历史成果", encoding="utf8")
    reg.execute("prepare_design", dict(params(), current_a=2))
    assert reg.status == "needs_input" and reg.design is None
    assert not list(reg.folder.iterdir()) and history.read_text(encoding="utf8") == "历史成果"


def test_forged_quote(tmp_path):
    reg = registry(tmp_path)
    args = dict(params(), evidence={"current_a": {"file":"task.md", "quote":"虚构的铭牌 15.2 A"}})
    with pytest.raises(ValueError, match="引文"):
        reg.execute("prepare_design", args)
    assert reg.design is None


def test_executable_logic():
    design = build(params())
    assert design["ir"]["schema_version"]
    assert any(r["id"] == "simulation" and r["status"] == "pass"
               for r in validate_design(design)["rules"])
