"""工程图模型 v1。ID 是项目标识；端子 label 是待复核的图面名称。"""
from collections import defaultdict
import hashlib
import json


TABLES = ("devices", "parts", "terminals", "nets", "wires", "bindings", "interlocks")


def revision(model):
    return hashlib.sha256(json.dumps(model, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


def empty_model():
    return {"schema_version": 1, **{name: [] for name in TABLES}}


def index(model, name):
    return {item["id"]: item for item in model[name]}


def load_model(text):
    model = json.loads(text)
    errors = validate(model)
    if errors:
        raise ValueError("；".join(errors))
    return model


def terminal_label(pin):
    number = pin.get("manufacturer_terminal")
    return pin["label"] if not number else f"{pin['label']} · {number}（资料待核）"


def validate(model):
    if not isinstance(model, dict) or model.get("schema_version") != 1:
        return ["schema_version: 不支持的结构版本"]
    errors = []
    required = {
        "devices": ("label",), "parts": ("device","sheet","kind","label"),
        "terminals": ("part","label"), "nets": ("sheet",),
        "wires": ("net","a","b"), "bindings": ("device","part","interface","signal","address","direction"),
        "interlocks": ("coil","contact","peer","accessory"),
    }
    for table in TABLES:
        rows = model.get(table)
        if not isinstance(rows, list):
            errors.append(f"{table}: 缺少对象数组")
            continue
        seen = set()
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or not all(
                isinstance(row.get(k), str) and row[k].strip() for k in ("id", *required[table])
            ):
                errors.append(f"{table}[{i}]: 缺少有效的标识或属性")
                continue
            if row["id"] in seen:
                errors.append(f"{table}/{row['id']}: 标识重复")
            seen.add(row["id"])
    if errors:
        return errors
    devices, parts, pins, nets, wires, bindings, locks = [index(model, k) for k in TABLES]
    def error(key, reason):
        errors.append(f"{key}: {reason}")
    for key, part in parts.items():
        if part["device"] not in devices or part["sheet"] not in ("main","control"):
            error(key, "器件引用或图页无效")
    for key, device in devices.items():
        if "bom" in device:
            row = device["bom"]
            if (not isinstance(row,dict) or set(row)!={"器件","数量","规格","依据"}
                or row["器件"]!=key or not isinstance(row["数量"],int) or row["数量"]<=0
                or not all(isinstance(row[k],str) and row[k].strip() for k in ("规格","依据"))):
                error(key,"BOM 器件标识、数量或来源不符")
    assigned = {}
    names = set()
    physical_numbers = set()
    for key, pin in pins.items():
        part = parts.get(pin["part"])
        number = pin.get("manufacturer_terminal")
        if number is not None and part:
            if not all(isinstance(v,str) and v.strip() for v in (number,pin.get("source"),pin.get("conditions"))):
                error(key,"厂家端号需附资料出处及适用条件")
            elif (part["device"],number) in physical_numbers:
                error(key,"同一器件厂家端号重复")
            else:
                physical_numbers.add((part["device"],number))
        if not part:
            error(key, "部件不存在 " + pin["part"])
        elif (part["device"],pin["label"]) in names:
            error(key, "同一设备端子编号重复")
        else:
            names.add((part["device"],pin["label"]))
    neighbors = defaultdict(lambda: defaultdict(set))
    pairs = set()
    for key, wire in wires.items():
        a, b, net = wire["a"], wire["b"], wire["net"]
        if net not in nets or a not in pins or b not in pins:
            error(key, f"无效引用 {net} {a} {b}")
            continue
        pair = frozenset((a,b))
        if a == b or pair in pairs:
            error(key, "自连或重复连接")
        pairs.add(pair)
        for pin in (a,b):
            if assigned.setdefault(pin, net) != net:
                error(key, pin + " 跨网短接")
            if parts.get(pins[pin]["part"], {}).get("sheet") != nets[net]["sheet"]:
                error(key, pin + " 不在同一图页")
        neighbors[net][a].add(b)
        neighbors[net][b].add(a)
    for pin in pins.keys() - assigned.keys():
        error(pin, "悬空端子")
    for net in nets:
        graph = neighbors[net]
        if not graph:
            error(net, "空网络")
            continue
        seen, stack = set(), [next(iter(graph))]
        while stack:
            node = stack.pop()
            if node not in seen:
                seen.add(node)
                stack.extend(graph[node]-seen)
        if seen != graph.keys():
            error(net, "同名网络不连通")
    addresses = set()
    for key, row in bindings.items():
        field = parts.get(row["part"], {})
        port = parts.get(row["interface"], {})
        if (field.get("device") != row["device"] or port.get("address") != row["address"]
            or port.get("kind") != {"输入":"input","输出":"driver"}.get(row["direction"],"invalid")
            or (row["direction"] == "输出" and field.get("kind") != "coil")):
            error(key, "非法逻辑/物理映射")
        key_addr = (port.get("device"),row["address"])
        if key_addr in addresses:
            error(key, "控制器地址重复")
        addresses.add(key_addr)
    for key, row in locks.items():
        coil, contact, peer = [parts.get(row[k],{}) for k in ("coil","contact","peer")]
        if (coil.get("kind") != "coil" or peer.get("kind") != "coil"
            or contact.get("kind") != "nc" or contact.get("device") != peer.get("device")
            or coil.get("device") == peer.get("device") or row["accessory"] not in devices):
            error(key, "互锁对象或触点归属无效")
    return errors
