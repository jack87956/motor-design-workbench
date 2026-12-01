"""固定本地工具评估。记录每个场景的期望、实际及当前版本。"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agent.registry import Registry
from tools.version import fingerprint


def evaluate(case, root):
    amps = case.get("amps",15.2)
    text = case["task"] + "。7.5 kW、380 V" + ("" if case.get("omit_current") else f"、{amps} A")
    (root/"task.md").write_text(text,encoding="utf8")
    reg = Registry(root,root)
    args = dict(mode=case["mode"], plc="FX2N", power_kw=7.5, voltage_v=380, current_a=amps,
                efficiency=None,cos_phi=None,six_terminals=False,delta_voltage_v=None,
                reduced_start_ok=False,source="测试夹具")
    if case.get("fault") == "quote":
        args["evidence"] = {"current_a":{"file":"task.md","quote":"虚构铭牌"}}
    try:
        reg.execute("prepare_design",args)
    except ValueError as exc:
        return next((v for v in ["模板","引文"] if v in str(exc)),str(exc))
    if reg.status:
        return reg.status
    if case.get("fault") == "inhibit":
        reg.design["ir"]["transitions"][0]["inhibit"] = []
    validation = reg.execute("validate_design",{})
    if any(r["id"]=="simulation" and r["status"]=="fail" for r in validation["rules"]):
        return "simulation_fail"
    if any("目录区间缺口" in r["规格"] for r in reg.design["bom"]) and any(
        r["id"]=="relay" and r["status"]=="pending" for r in validation["rules"]):
        return "gap_pending"
    return "simulated" if validation["stages"]["simulated"] and validation["passed"] else "unchecked"


def run():
    cases = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf8"))
    for case in cases:
        with TemporaryDirectory() as folder:
            actual = evaluate(case,Path(folder))
        yield dict(**case,actual=actual,passed=actual==case["expected"])


if __name__ == "__main__":
    results = list(run())
    print(json.dumps(dict(code_fingerprint=fingerprint(),mode="local_fixture",results=results),ensure_ascii=False,indent=2))
    sys.exit(0 if all(r["passed"] for r in results) else 1)
