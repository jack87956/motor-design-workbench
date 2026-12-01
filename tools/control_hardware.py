"""冻结性质包中的设备、接点与电源约束。"""
import re
from pathlib import Path

DC24 = "dc24_discrete"
DC_LOADS = {
    "solenoid": "电磁阀",
    "indicator": "指示灯",
    "alarm": "报警器",
    "relay": "继电器线圈",
    "dc_load": "两端直流负载",
}
_TAG = re.compile(r"[A-Z][A-Z0-9_]{0,23}")
_VOLTAGE = re.compile(r"(?<![\d.])24\s*(?:V\s*DC|VDC|伏\s*直流|V\s*直流)|(?:DC|直流)\s*24\s*[V伏]", re.I)
_RESERVED_TAGS = {"PLC", "SUPPLY", "CONTROL", "INPUT_SUPPLY", "QF_DI", "QF_DO"}


def hardware_errors(pack):
    if "hardware" not in pack:
        return []
    hardware = pack["hardware"]
    if not isinstance(hardware, dict) or hardware.get("profile") != DC24:
        return [f"hardware.profile: 当前设备综合支持 {DC24}"]
    if set(hardware) != {"profile", "supply_evidence", "inputs", "outputs"}:
        return ["hardware: 需要 profile、supply_evidence、inputs、outputs"]

    errors = []
    source = hardware["supply_evidence"]
    if (
        not isinstance(source, dict) or set(source) != {"file", "quote"}
        or not all(isinstance(v, str) and v.strip() for v in source.values())
        or not _VOLTAGE.search(source["quote"])
    ):
        errors.append("hardware.supply_evidence: 需要资料路径和含 24 V DC 的原文")

    devices = set()
    input_contacts = {}
    for direction, field in (("inputs", "contact"), ("outputs", "kind")):
        rows = hardware[direction]
        if not isinstance(rows, list) or not rows:
            errors.append(f"hardware.{direction}: 需要非空设备数组")
            continue
        signals = set()
        for i, row in enumerate(rows):
            path = f"hardware.{direction}[{i}]"
            fields = {"signal", "device", "label", field}
            if direction == "outputs":
                fields.add("cutoff_inputs")
            if not isinstance(row, dict) or set(row) != fields:
                errors.append(f"{path}: 需要字段 {', '.join(sorted(fields))}")
                continue
            signal, device, label = (row[k] for k in ("signal", "device", "label"))
            if not isinstance(signal, str) or not _TAG.fullmatch(signal) or signal in signals:
                errors.append(f"{path}.signal: 需使用不重复的大写信号标识")
                continue
            signals.add(signal)
            if (
                not isinstance(device, str) or not _TAG.fullmatch(device)
                or device in devices or device in _RESERVED_TAGS or re.fullmatch(r"(KA|QF)\d+", device)
            ):
                errors.append(f"{path}.device: 设备代号无效、重复或与生成设备冲突")
            else:
                devices.add(device)
            if not isinstance(label, str) or not label.strip() or "\n" in label or "\r" in label:
                errors.append(f"{path}.label: 需要单行设备名称")
            if direction == "inputs":
                if row["contact"] not in ("no", "nc"):
                    errors.append(f"{path}.contact: 需要 no（常开）或 nc（常闭）")
                input_contacts[signal] = row["contact"]
            else:
                if not isinstance(row["kind"], str) or row["kind"] not in DC_LOADS:
                    errors.append(f"{path}.kind: 可用类型为 {', '.join(DC_LOADS)}")
                cutoffs = row["cutoff_inputs"]
                if not isinstance(cutoffs, list) or any(
                    not isinstance(x, str) or input_contacts.get(x) != "nc" for x in cutoffs
                ) or len(set(cutoffs)) != len(cutoffs):
                    errors.append(f"{path}.cutoff_inputs: 必须是无重复的已声明常闭输入，可为空数组")

        declared = pack.get(f"required_{direction}")
        if (
            not isinstance(declared, list) or not all(isinstance(x, str) for x in declared)
            or len(declared) != len(signals) or set(declared) != signals
        ):
            errors.append(f"hardware.{direction}: 每个已声明信号必须有且仅有一个设备映射")
    return errors


def check_hardware_evidence(pack, task_root):
    if "hardware" not in pack:
        return
    from .files import read_material

    errors = hardware_errors(pack)
    if errors:
        raise ValueError("；".join(errors))
    source = pack["hardware"]["supply_evidence"]
    try:
        original = read_material(Path(task_root).resolve(), source["file"])
    except OSError as exc:
        raise ValueError(f"无法读取电源依据 {source['file']}") from exc
    if source["quote"] not in original:
        raise ValueError(f"电源引文与 {source['file']} 原文不符，请核对并采用真实摘录")


def hardware_properties(hardware):
    """由实际串联常闭接点生成校验，确保 PLC 命令也尊重切断条件。"""
    return [
        {
            "id": f"HW-CUTOFF-{row['signal']}",
            "kind": "safety",
            "description": f"{row['device']} 通电命令仅在 {', '.join(row['cutoff_inputs'])} 均闭合时允许",
            "check_initial": True,
            "expr": {"implies": [
                {"output": row["signal"]},
                {"and": [{"input": signal} for signal in row["cutoff_inputs"]]},
            ]},
        }
        for row in hardware["outputs"] if row["cutoff_inputs"]
    ]
