"""非编译的 FX2N 基本指令初稿；M 地址需结合实际项目分配。"""


def instructions(ir):
    if ir["schema_version"] != 1 or ir["behavior"] != "scan" or ir["reset_priority"] != "first":
        raise ValueError("当前 IR 尚无 FX2N 导出支持")
    address = {row["器件"]:row["地址"] for row in ir["io"]}
    address["POWER"] = "M8000"
    health = [address[key] for key in ir["healthy"]]
    lines = []
    for i, row in enumerate(ir["transitions"]):
        lines.extend([f"LD {address[row['rising']]}", f"ANI M{10+i}"])
        lines.extend(f"AND {address[key]}" for key in row["requires"])
        lines.extend(f"ANI {address[key]}" for key in row["inhibit"])
        lines.append(f"OR {address[row['latch']]}")
        lines.extend(f"AND {key}" for key in health)
        lines.extend(["AND M0","ANI M8002",f"OUT M{20+i}"])
    for i, row in enumerate(ir["transitions"]):
        lines.extend([f"LD M{20+i}",f"OUT {address[row['latch']]}",f"LD {address[row['rising']]}",f"OUT M{10+i}"])
    lines.append(f"LD {health[0]}")
    lines.extend(f"AND {key}" for key in health[1:])
    return lines + ["OUT M0","END"]
