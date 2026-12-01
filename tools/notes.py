"""自由说明只允许复述已有工程参数，具体选型按结构化清单展示。"""
import re
import unicodedata


def check_note(note, design):
    text = unicodedata.normalize("NFKC",note)
    if re.search(r"(?:已(?:经)?通过|验证通过|可直接|确保|保证).{0,8}(?:实机|现场|施工|投运|安全|验收)|(?:实机|现场|工程验收).{0,6}(?:通过|合格)|可直接下载", text):
        raise ValueError("说明中的验证或投运结论缺少记录")
    specs = " ".join(r["规格"] for r in design["bom"])
    for model in re.findall(r"\b[A-Za-z]+\d+[A-Za-z][A-Za-z0-9-]*\b",text,flags=re.ASCII):
        if model.lower() not in specs.lower():
            raise ValueError("说明中的型号缺少清单依据")
    p = design["params"]
    values = {"kw":p["power_kw"],"千瓦":p["power_kw"],"v":p["voltage_v"],"伏":p["voltage_v"],
              "a":design["current"],"安":design["current"]}
    for clause in re.split(r"[，,。；;\n]",text):
        for m in re.finditer(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)\s*(mm²|mm2|kva|ka|kw|hz|ms|a|v|s|千瓦|伏|安|秒)(?![a-z])",clause,re.I):
            unit = m[2].lower()
            if (unit not in values or abs(float(m[1])-values[unit]) > 1e-8
                or re.search(r"熔断|接触器|断路器|继电器|整定|线圈|导线|保护器",clause)):
                raise ValueError("补充说明的工程数值缺少对应依据，请使用本版结构化计算或清单")
