"""附引文的现场计算表。导入已有候选供复核。"""
import csv
import io

CONDITIONS = {"QF":["现场预期短路电流","启动条件","厂家配合表","实际器件","分断能力","整定条件"],
              "W":["敷设方式","环境温度","线路长度","成组校正","保护配合","短路耐受","压降"]}


def candidate_rows(text, file):
    results = []
    for index, row in enumerate(csv.DictReader(io.StringIO(text)), 2):
        tag = row.get("器件")
        if tag not in CONDITIONS or "候选规格" not in row:
            continue
        fields = ["候选规格","资料出处",*CONDITIONS[tag]]
        missing = [k for k in fields if (row.get(k) or "").strip() in ("","待核","未知")]
        results.append(dict(tag=tag, candidate=None if missing else row["候选规格"],
                            evidence={k:row.get(k) for k in fields}, file=file, row=index,
                            missing=missing, status="pending"))
    return results
