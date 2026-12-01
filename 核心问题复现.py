"""电机控制设计工作台独立回归复现；在项目根目录运行：python 核心问题复现.py
依赖原项目的 jsonschema，复现前请勿将本脚本部署至生产系统。
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from agent.registry import Registry
from tools.design import build, validate_design

params = dict(
    mode="reverse", plc="FX2N", power_kw=7.5, voltage_v=380, current_a=15.2,
    efficiency=None, cos_phi=None, six_terminals=False, delta_voltage_v=None,
    reduced_start_ok=False, source="未核实的自述出处",
)

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "task.md").write_text(
        "请设计7.5kW、380V、15.2A三相电动机正反转，必须有正反转互锁和停稳换向。",
        encoding="utf-8",
    )
    folder = root / "output"; folder.mkdir()
    reg = Registry(root, folder)
    result = reg.execute("prepare_design", {**params, "mode": "direct"})
    checked = reg.execute("validate_design", {})
    reg.execute("export_design_files", {"note": "错误模式验证"})
    headline = (folder / "design_report.md").read_text(encoding="utf-8").splitlines()[0]
    print("复现1 用户要求正反转 -> 工具接受直接启动:", checked["passed"], headline)
    assert checked["passed"] is True
    assert "直接启动" in headline

    d = build({**params, "current_a": 2.0})
    checked = validate_design(d)
    maximum_s = 3**0.5 * 380 * 2.0 / 1000
    print("复现2 7.5kW输出, 最大视在输入功率", round(maximum_s, 3), "kVA -> 校验通过:", checked["passed"])
    assert checked["passed"] is True

    print("复现3 任意来源文字仍通过:", validate_design(build(params))["passed"])
    print("复现4 逻辑是自然语言而非PLC程序:", d["logic"])
