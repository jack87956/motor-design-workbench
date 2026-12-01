"""版本化扫描模型。状态由上一扫描的输出锁存及输入电平组成。"""
import hashlib
import itertools
import json
from collections import deque
from functools import lru_cache


def make_ir(mode, io, bom):
    outputs = [row["器件"] for row in io if row["方向"] == "输出"]
    ir = dict(schema_version=1, scope="single_motor", io=[dict(row) for row in io],
              devices=[dict(row) for row in bom], outputs=outputs, reset_priority="first",
              healthy=["POWER", "SB0", "FR"], transitions=[], timers=[],
              behavior="pending" if mode == "star_delta" else "scan")
    if ir["behavior"] == "scan":
        for index, tag in enumerate(outputs):
            other = [item for item in outputs if item != tag]
            ir["transitions"].append(dict(latch=tag, rising=f"SB{index+1}",
                requires=["ZS"] if other else [], inhibit=other + ([f"SB{2-index}"] if other else [])))
    return ir


def describe(ir):
    lines = ["、".join(ir["healthy"]) + " 为 1 表示健康；失去任一条件撤销输出。复位后需重新按启动。"]
    for row in ir["transitions"]:
        lines.append(f"{row['rising']} 上升沿锁存 {row['latch']}；需有效信号 "
                     + ("、".join(row["requires"]) or "无")
                     + "；禁止条件 " + ("、".join(row["inhibit"]) or "无") + "。")
    return lines


def scan(ir, latched, before, now):
    healthy = set(ir["healthy"])
    start = {row["latch"] for row in ir["transitions"]
             if row["rising"] in now - before and set(row["requires"]) <= now
             and not set(row["inhibit"]) & (now | latched)}
    if not healthy <= now or not healthy <= before:
        return frozenset(start if ir["reset_priority"] != "first" else ())
    return latched | start


def reference(mode, state, prev, now):
    healthy = {"POWER", "SB0", "FR"}
    if not healthy <= now or not healthy <= prev:
        return frozenset()
    if state:
        return state
    if mode == "direct":
        return frozenset(["KM1"] if "SB1" in now-prev else [])
    buttons = now & {"SB1","SB2"}
    if "ZS" in now and len(buttons) == 1 and buttons.isdisjoint(prev):
        return frozenset(["KMF" if "SB1" in buttons else "KMR"])
    return frozenset()


def simulate(ir, mode):
    encoded = json.dumps(ir, sort_keys=True, ensure_ascii=False)
    # Decode a copy so mutation of reports cannot alter a cached verification.
    if ir.get("schema_version") != 1:
        return dict(status="fail", reason="IR 版本无法执行")
    try:
        return json.loads(_verify(encoded, mode))
    except (KeyError, TypeError, ValueError):
        return dict(status="fail", reason="IR 转移结构无效")


@lru_cache(maxsize=64)
def _verify(encoded, mode):
    ir = json.loads(encoded)
    digest = hashlib.sha256(encoded.encode()).hexdigest()
    result = dict(ir_sha256=digest, status="pending", trace=[], scope="布尔扫描模型；接线及实机待核")
    if mode not in ("direct","reverse") or ir.get("behavior") != "scan":
        return json.dumps(result)
    names = ["POWER","SB0","FR","SB1"] + (["SB2","ZS"] if mode == "reverse" else [])
    inputs = [frozenset(n for n,b in zip(names,bits) if b)
              for bits in itertools.product([False,True], repeat=len(names))]
    empty = frozenset()
    queue = deque([(empty, empty, [])])
    seen = {(empty,empty)}
    checked = 0
    witnesses = {}
    while queue:
        state, prev, path = queue.popleft()
        for now in inputs:
            actual = scan(ir,state,prev,now)
            expected = reference(mode,state,prev,now)
            checked += 1
            def record():
                return path + [dict(on=sorted(now), expected=sorted(expected), actual=sorted(actual))]
            if actual != expected:
                result.update(status="fail",trace=record(), scans=checked)
                return json.dumps(result)
            for tag in actual:
                if tag not in witnesses:
                    witnesses[tag] = record()
            if (actual,now) not in seen:
                seen.add((actual,now))
                queue.append((actual,now,record()))
    result.update(status="pass", witnesses=witnesses, scans=checked, states=len(seen))
    return json.dumps(result)
