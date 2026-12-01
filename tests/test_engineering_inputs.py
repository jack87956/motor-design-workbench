from test_design import params
from agent.registry import Registry
from tools.design import build,validate_design


def test_start_current_not_rated(tmp_path):
    (tmp_path/"task.md").write_text("直接启动。输出功率 7.5 kW，额定电压 380 V，启动电流 30 A。",encoding="utf8")
    reg = Registry(tmp_path,tmp_path)
    reg.execute("prepare_design",dict(params("direct"),current_a=30))
    assert reg.status == "needs_input" and reg.design is None


def test_legacy_ir_requires_regeneration():
    d = build(params())
    del d["ir"]
    assert not validate_design(d)["passed"]
