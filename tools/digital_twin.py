"""按毫秒扫描的会话与基于工程网表的导通检查。"""
from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from .control_exec import TIMER_RUNNING, counter_dict, initial_config, step_timed_scan, timer_dict
from .control_spec import normalize_spec


_SVG = "http://www.w3.org/2000/svg"
_NS = f"{{{_SVG}}}"
ET.register_namespace("", _SVG)


@dataclass(frozen=True)
class TwinState:
    state_id: str
    prev_inputs: frozenset
    timer_states: dict
    timer_elapsed_ms: dict
    counter_values: dict
    step: int = 0
    last_transition: str | None = None
    history: tuple = ()


def _norm(spec):
    return spec if isinstance(spec.get("states"), dict) else normalize_spec(spec)


def _active(signals):
    return frozenset(k for k, v in signals.items() if v) if isinstance(signals, Mapping) else frozenset(signals)


def init_twin(spec):
    norm = _norm(spec)
    state, inputs, timers, counters = initial_config(norm)
    statuses = timer_dict(norm, timers)
    return TwinState(state, inputs, statuses, {tid: 0.0 if value == TIMER_RUNNING else None
                     for tid, value in statuses.items()}, counter_dict(norm, counters))


def step_twin(spec, state, inputs, dt_ms=0):
    norm = _norm(spec)
    current = _active(inputs)
    unknown = current - set(norm["inputs"])
    if unknown:
        raise ValueError(f"未声明仿真输入 {', '.join(sorted(unknown))}")
    config = (
        state.state_id, state.prev_inputs,
        tuple(state.timer_states[tid] for tid in norm["timer_order"]),
        tuple(state.counter_values[cid] for cid in norm["counter_order"]),
    )
    (sid, _, timers, counters), elapsed, transition, due = step_timed_scan(
        norm, config, state.timer_elapsed_ms, current, dt_ms,
    )
    statuses, values = timer_dict(norm, timers), counter_dict(norm, counters)
    event = dict(
        step=state.step + 1, from_state=state.state_id, state=sid, transition=transition, dt_ms=dt_ms,
        inputs=sorted(current), rising=sorted(current - state.prev_inputs), falling=sorted(state.prev_inputs - current),
        outputs=sorted(norm["states"][sid]["outputs"]), expired=sorted(due),
        timers=statuses, elapsed_ms=elapsed, counters=values,
    )
    return TwinState(sid, current, statuses, elapsed, values, event["step"], transition,
                     (*state.history[-49:], event))


def advance_to_next_timer(spec, state, inputs):
    norm = _norm(spec)
    remaining = [
        max(0, norm["timers"][tid]["preset_ms"] - (state.timer_elapsed_ms[tid] or 0))
        for tid, status in state.timer_states.items() if status == TIMER_RUNNING
    ]
    return step_twin(norm, state, inputs, min(remaining)) if remaining else state


class _Netlist:
    def __init__(self, model):
        self.parts = {part["id"]: part for part in model["parts"]}
        self.pins = defaultdict(list)
        for terminal in model["terminals"]:
            self.pins[terminal["part"]].append(terminal["id"])
        self.wires = {"main": [], "control": []}
        sheets = {net["id"]: net["sheet"] for net in model["nets"]}
        self.net_by_pin = {}
        for wire in model["wires"]:
            self.wires[sheets[wire["net"]]].append((wire["a"], wire["b"]))
            self.net_by_pin[wire["a"]] = self.net_by_pin[wire["b"]] = wire["net"]

    def graph(self, sheet, closed):
        adjacency = defaultdict(set)
        for a, b in self.wires[sheet]:
            adjacency[a].add(b)
            adjacency[b].add(a)
        for pid in closed:
            if self.parts[pid]["sheet"] == sheet and len(self.pins[pid]) == 2:
                a, b = self.pins[pid]
                adjacency[a].add(b)
                adjacency[b].add(a)
        return adjacency

    def source(self, part):
        return next(iter(self.pins.get(part, ())), None)

    def nets_at(self, pins):
        return {self.net_by_pin[pin] for pin in pins if pin in self.net_by_pin}


def _paths(graph, source):
    if source is None:
        return {}
    parents = {source: None}
    queue = deque([source])
    while queue:
        node = queue.popleft()
        for neighbor in graph[node]:
            if neighbor not in parents:
                parents[neighbor] = node
                queue.append(neighbor)
    return parents


def _path(past, target):
    path = set()
    while target is not None:
        path.add(target)
        target = past[target]
    return path


def _load_paths(netlist, graph, source, ret, parts):
    """在断开所有线圈或负载的图中，分别从两端追踪。每条闭合路径恰含一个负载。"""
    feed = _paths(graph, netlist.source(source))
    back = _paths(graph, netlist.source(ret))
    energized, path_pins = set(), set()
    if not feed or not back or feed.keys() & back.keys():
        return energized, path_pins
    for part in parts:
        pins = netlist.pins[part]
        if len(pins) != 2:
            continue
        for a, b in (pins, pins[::-1]):
            if a in feed and b in back:
                energized.add(part)
                path_pins.update(_path(feed, a) | _path(back, b))
                break
    return energized, path_pins


def _control_paths(model, netlist, inputs, outputs, held):
    contacts = {b["part"]: b["signal"] for b in model["bindings"] if b["direction"] == "输入"}
    drivers = {b["interface"]: b["signal"] for b in model["bindings"] if b["direction"] == "输出"}
    signal_by_device = {b["device"]: b["signal"] for b in model["bindings"] if b["direction"] == "输入"}
    locks = {row["contact"]: row["peer"] for row in model["interlocks"]}
    closed, faults, coils = set(), set(), []
    for pid, part in netlist.parts.items():
        if part["sheet"] != "control":
            continue
        kind = part["kind"]
        if pid in contacts:
            conducting = contacts[pid] in inputs
        elif pid in drivers:
            conducting = drivers[pid] in outputs
        elif pid in locks:
            conducting = locks[pid] not in held
        elif kind == "nc":
            conducting = signal_by_device.get(part["device"], part["device"]) in inputs
            if not conducting:
                faults.add(pid)
        elif kind == "coil":
            coils.append(pid)
            conducting = False
        else:
            conducting = kind in ("breaker", "terminal_link")
        if conducting:
            closed.add(pid)

    if "POWER" in contacts.values() and "POWER" not in inputs:
        return set(), set(), closed, faults
    graph = netlist.graph("control", closed)
    energized, pins = _load_paths(netlist, graph, "CONTROL/feed", "CONTROL/return", coils)
    di = _paths(graph, netlist.source("INPUT_SUPPLY/feed"))
    for row in model["bindings"]:
        pin = netlist.source(row["interface"])
        if row["direction"] == "输入" and pin in di:
            pins.update(_path(di, pin))
    return energized, netlist.nets_at(pins), closed, faults


def _ac_paths(netlist, graph):
    phase_paths = {phase: _paths(graph, netlist.source(f"SUPPLY/{phase}")) for phase in ("L1", "L2", "L3")}
    phase_by_pin = defaultdict(set)
    for phase, tree in phase_paths.items():
        for pin in tree:
            phase_by_pin[pin].add(phase)
    motor_ports = defaultdict(dict)
    for pid, part in netlist.parts.items():
        if part["sheet"] == "main" and part["kind"] == "port":
            motor_ports[part["device"]][pid.rsplit("/", 1)[-1]] = netlist.source(pid)

    energized, active_pins = set(), set(phase_by_pin)
    for device, ports in motor_ports.items():
        if {"U", "V", "W"} <= ports.keys():
            windings = [phase_by_pin[ports[key]] for key in "UVW"]
            if all(len(phase) == 1 for phase in windings) and len(set.union(*windings)) == 3:
                energized.add(device)
            continue
        if not {"U1", "V1", "W1", "U2", "V2", "W2"} <= ports.keys():
            continue
        heads = [phase_by_pin[ports[pole + "1"]] for pole in "UVW"]
        tails = [ports[pole + "2"] for pole in "UVW"]
        if not all(len(phase) == 1 for phase in heads) or len(set.union(*heads)) != 3:
            continue
        return_phases = [phase_by_pin[pin] for pin in tails]
        if all(len(phase) == 1 and phase != head for phase, head in zip(return_phases, heads)):
            energized.add(device)
        elif not any(return_phases):
            neutral = _paths(graph, tails[0])
            if all(pin in neutral for pin in tails):
                energized.add(device)
                for pin in tails:
                    active_pins.update(_path(neutral, pin))
    return energized, netlist.nets_at(active_pins)


def solve_circuit_conductance(eng_model, active_inputs, plc_outputs, *, previous_coils=None):
    """求控制回路的实际吸合，再用吸合结果闭合主回路触头。"""
    netlist = _Netlist(eng_model)
    inputs, outputs = _active(active_inputs), _active(plc_outputs)
    coils, nets, closed, faults = _control_paths(eng_model, netlist, inputs, outputs, set(previous_coils or ()))
    if previous_coils is None and eng_model["interlocks"]:
        coils, nets, closed, faults = _control_paths(eng_model, netlist, inputs, outputs, coils)
    coil_devices = {netlist.parts[pid]["device"] for pid in coils}
    load_parts = []
    for pid, part in netlist.parts.items():
        if part["sheet"] != "main":
            continue
        if part["kind"] == "load":
            load_parts.append(pid)
        elif part["kind"] in ("breaker", "thermal", "terminal_link", "resistor") or (
                part["kind"] == "no" and part["device"] in coil_devices):
            closed.add(pid)
    graph = netlist.graph("main", closed)
    if netlist.source("SUPPLY/feed"):
        loads, path = _load_paths(netlist, graph, "SUPPLY/feed", "SUPPLY/return", load_parts)
        motors = set()
        nets |= netlist.nets_at(path)
    else:
        loads = set()
        motors, main_nets = _ac_paths(netlist, graph)
        nets |= main_nets
    return {
        "energized_nets": nets, "energized_coils": coils, "energized_motors": motors,
        "energized_loads": {netlist.parts[pid]["device"] for pid in loads},
        "closed_parts": closed, "open_fault_parts": faults,
    }


def _style(element, styles):
    existing = element.get("style", "").rstrip(";")
    element.set("style", ";".join(item for item in (existing, styles) if item))


def highlight_circuit_svg(svg_text, conductance_result, sheet):
    root = ET.fromstring(svg_text)
    color = "#d92d20" if sheet == "main" else "#0f766e"
    live = conductance_result["energized_nets"]
    for element in root.iter():
        if element.get("data-net") in live:
            _style(element, f"stroke:{color};stroke-width:3")
        if element.get("data-junction") in live:
            _style(element, f"fill:{color};stroke:{color}")

    outlines = defaultdict(list)
    for group in root.findall(".//*[@data-part]"):
        part, device = group.get("data-part"), group.get("data-device")
        if part in conductance_result["open_fault_parts"]:
            _style(group, "filter:drop-shadow(0 0 3px #f59e0b)")
            for path in group.findall(f"{_NS}path"):
                _style(path, "stroke:#b45309;stroke-width:3")
            group.set("data-twin-state", "open-fault")
        if part in conductance_result["energized_coils"]:
            tag = part
        elif device in conductance_result["energized_motors"] | conductance_result["energized_loads"]:
            tag = device
        else:
            continue
        group.set("data-twin-state", "energized")
        for circle in group.findall(f".//{_NS}circle"):
            _style(circle, f"stroke:{color};stroke-width:2.6")
            outlines[tag].append((float(circle.get("cx")), float(circle.get("cy"))))
        for path in group.findall(f"{_NS}path"):
            _style(path, f"stroke:{color};stroke-width:2.8")
    for tag, points in outlines.items():
        xs, ys = zip(*points)
        ET.SubElement(root, _NS + "rect", {
            "x": f"{min(xs)-19:g}", "y": f"{min(ys)-8:g}",
            "width": f"{max(xs)-min(xs)+38:g}", "height": f"{max(ys)-min(ys)+16:g}",
            "rx": "6", "fill": "none", "stroke": color, "stroke-width": "1.5", "data-twin-device": tag,
        })
    return ET.tostring(root, encoding="unicode")


def highlight_state_svg(svg_text, twin_state, norm_spec):
    root = ET.fromstring(svg_text)
    norm = _norm(norm_spec)
    for group in root.findall(".//*[@data-state]"):
        if group.get("data-state") == twin_state.state_id:
            rect = group.find(f"{_NS}rect")
            if rect is not None:
                _style(rect, "fill:#dcfce7;stroke:#15803d;stroke-width:4")
            group.set("data-twin-state", "active")
    source = twin_state.history[-1]["from_state"] if twin_state.history else None
    for element in root.findall(".//*[@data-transition]"):
        if (element.get("data-transition") == twin_state.last_transition and
                element.get("data-from") in (None, source)):
            color_style = "fill:#166534;font-weight:bold" if element.tag == _NS + "text" else "stroke:#15803d;stroke-width:3.5"
            _style(element, color_style)
    band = ET.SubElement(root, _NS + "g", {"data-twin-banner": "true"})
    ET.SubElement(band, _NS + "rect", {"x": "24", "y": "67", "width": "800", "height": "28",
                                      "rx": "6", "fill": "#ecfdf5"})
    label = ET.SubElement(band, _NS + "text", {"x": "35", "y": "86", "style": "fill:#166534;font-weight:bold"})
    info = [f"第 {twin_state.step} 拍 · {twin_state.state_id}"]
    info += [f"{tid} {(elapsed or 0):g}/{norm['timers'][tid]['preset_ms']:g} ms"
             for tid, elapsed in twin_state.timer_elapsed_ms.items()]
    info += [f"{cid} {value}/{norm['counters'][cid]['preset']}" for cid, value in twin_state.counter_values.items()]
    label.text = " · ".join(info)
    return ET.tostring(root, encoding="unicode")
