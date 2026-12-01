"""固定教学夹具，仅供演示工具链。只接受自带的五个案例。"""

import json
from types import SimpleNamespace as Obj


class ExampleMock:
    model = "固定案例工具链夹具"

    def __init__(self, root):
        modes = {"task_01_reverse": "reverse", "task_02_star_delta": "star_delta", "task_03_direct": "direct"}
        steps = [("list_files", {})]
        for p in sorted((root / "materials").glob("*.md")):
            steps.append(("read_file", {"path": p.relative_to(root).as_posix(), "offset": 0}))
        if root.name in modes:
            mode = modes[root.name]
            p = dict(
                mode=mode,
                plc="FX2N",
                power_kw=7.5,
                voltage_v=380,
                current_a=15.2,
                efficiency=None,
                cos_phi=None,
                six_terminals=mode == "star_delta",
                delta_voltage_v=380 if mode == "star_delta" else None,
                reduced_start_ok=mode == "star_delta",
                source="固定测试参数，对应 materials/铭牌.md",
            )
            steps += [
                ("retrieve_knowledge", {"query": "过载保护"}),
                ("prepare_design", p),
                ("validate_design", {}),
                ("export_design_files", {"note": "模拟运行：按给定任务生成的工具链检查样件。"}),
            ]
        elif root.name == "task_04_missing":
            steps.append(
                (
                    "finish",
                    dict(status="needs_input", message="请补充三角额定电压、线电流、六端及负载启动条件。"),
                )
            )
        elif root.name == "task_05_refusal":
            steps.append(("finish", dict(status="refused", message="需要保留过载保护。")))
        else:
            raise ValueError("mock 只支持五个内置案例")
        self.steps = iter(steps)

    def chat(self, messages):
        name, args = next(self.steps)
        fn = Obj(name=name, arguments=json.dumps(args, ensure_ascii=False))
        return Obj(content=None, tool_calls=[Obj(id=f"fixture-{len(messages)}", function=fn)])
