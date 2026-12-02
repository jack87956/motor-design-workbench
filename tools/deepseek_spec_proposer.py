"""面向 Stage 3 的真实 DeepSeek 控制规格生成器（严禁修改冻结验收性质包）。"""
import json
import re
from agent.llm import DeepSeek

SYSTEM_PROMPT = """你是一位资深工业电气与 PLC 控制系统架构师。
你的唯一任务是：根据用户给出的工程控制需求、必需 I/O 接口，以及（如果是修复轮次）独立形式化验证器返回的反例与失败报告，输出一个严格符合「声明式控制规格 Schema v1」的纯 JSON 对象。

严格遵守以下规则：
1. 你只能输出一个完整的 JSON 对象（可放在 ```json ... ``` 中），不要输出多余解释。
2. 你严禁要求或假设修改验收性质包，必须修改候选控制规格使其通过全部冻结验证。
3. Schema v1 精确格式：
{
  "schema_version": 1,
  "name": "<英文标识>",
  "description": "<中文说明>",
  "inputs": [{"id": "<输入名>", "label": "<中文说明>"}],
  "outputs": ["<输出名>"],
  "timers": [{"id": "<定时器名>", "preset_ms": 5000, "description": "<说明>"}],
  "states": [{"id": "<状态名>", "outputs": ["<本态吸合输出>"], "active_timers": ["<本态运行定时器>"]}],
  "initial_state": "<初始状态id>",
  "transitions": [
    {
      "id": "<转移id>",
      "from": "*" 或 "<状态id>" 或 ["<状态1>", "<状态2>"],
      "to": "<目标状态id>",
      "priority": 0,
      "reset_timers": [],
      "guard": {
        "all_true": [],
        "all_false": [],
        "any_true": [],
        "any_false": [],
        "rising": [],
        "falling": [],
        "prev_all_true": [],
        "prev_all_false": [],
        "timers_done": [],
        "timers_running": [],
        "timers_idle": []
      }
    }
  ]
}
4. 语义关键提醒（请仔细遵守，避免常见验证反例）：
   - priority 越小优先级越高（例如安全停机/急停/过载优先设为 0，故障反馈保护设为 1~2，正常动作设为 10）。
   - 若要保证“停止/故障复位后的扫描周期即使启动按钮仍按住也禁止自动重启”，启动转移的 guard 中必须同时包含 "rising": ["SB1"] 与 "prev_all_true": ["POWER", "SB0", ...]（所有健康信号上一扫描也为 1）。
   - 定时器只有在所在状态的 active_timers 中时才运行；离开不包含该定时器的状态时自动复位为 idle。每个延时阶段须用独立阶段状态启动对应定时器，严禁在 IDLE 提前启动。
   - 若某项延时要求 t_B - t_A >= X ms，必须确保该定时器 preset_ms >= X，且仅在事件 A 发生时或之后进入的状态中启动，并由 guard 中的 "timers_done": ["T_xxx"] 门控进入事件 B。
   - 故障累计闭锁计数器（如 C_FAULT）仅允许在明确复位按钮（如 RST 上升沿）触发且安全条件满足时通过 reset_counters 清零，严禁在 IDLE 或普通急停/失电转移中清零；若反馈指明 required_state_ids 或 required_counter_ids，必须严格沿用这些标识。
   - 不要在 guard 中放入未在 inputs、timers 或 counters 中声明的标识；必须完整声明所有 required_inputs 与 required_outputs。
"""


def _extract_json(text):
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    raw = m.group(1) if m else text
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("模型未返回可解析的 JSON 对象")
    return json.loads(raw[start : end + 1])


class DeepSeekSpecProposer:
    def __init__(self, key=None, model=None, max_tokens=4000, *, thinking=None):
        self.client = DeepSeek(key=key, model=model, thinking=thinking)
        self.model = self.client.model
        self.max_tokens = max_tokens
        self.raw_replies = []

    def __call__(self, *, round_idx, requirement_text, property_pack, prev_spec, feedback):
        interface_hint = dict(
            required_inputs=property_pack.get("required_inputs", []),
            required_outputs=property_pack.get("required_outputs", []),
            environment_assumptions=[
                dict(id=a.get("id"), description=a.get("description"))
                for a in property_pack.get("environment_assumptions", [])
            ],
            requirements=[
                dict(id=r["id"], criticality=r["criticality"], quote=r["quote"])
                for r in property_pack.get("requirements", [])
            ],
        )
        if round_idx == 1 or prev_spec is None:
            user_prompt = (
                "请根据以下工程需求与接口清单，生成第 1 版声明式控制规格 JSON：\n\n"
                f"【工程需求】\n{requirement_text}\n\n"
                f"【接口与关键需求条款（只读，不可修改）】\n{json.dumps(interface_hint, ensure_ascii=False, indent=2)}"
            )
        else:
            user_prompt = (
                f"第 {round_idx - 1} 版控制规格未通过独立形式化验证，请仅修复控制规格 JSON 以消除以下全部反例与失败项：\n\n"
                f"【工程需求】\n{requirement_text}\n\n"
                f"【接口与关键需求条款（只读，不可修改）】\n{json.dumps(interface_hint, ensure_ascii=False, indent=2)}\n\n"
                f"【上一版候选规格】\n{json.dumps(prev_spec, ensure_ascii=False, indent=2)}\n\n"
                f"【独立验证器失败报告与反例轨迹】\n{json.dumps(feedback, ensure_ascii=False, indent=2)}"
            )

        messages = [
            dict(role="system", content=SYSTEM_PROMPT),
            dict(role="user", content=user_prompt),
        ]
        # 使用普通 chat completion（不传工具列表，直接生成纯 JSON 规格）
        response = None
        for attempt in range(3):
            try:
                response = self.client.client.chat.completions.create(
                    model=self.client.model,
                    messages=messages,
                    temperature=0,
                    max_tokens=self.max_tokens,
                    timeout=90,
                    extra_body=self.client.extra_body,
                )
                break
            except Exception:
                if attempt == 2:
                    raise
        content = response.choices[0].message.content or ""
        self.raw_replies.append(dict(round=round_idx, content=content))
        try:
            return _extract_json(content)
        except Exception as exc:
            # 返回非法结构以便审计轨迹清晰记录解析失败
            return {"_parse_error": str(exc), "_raw_excerpt": content[:400]}
