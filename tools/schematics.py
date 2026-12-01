"""从已校验的设计与 I/O 表绘制电机原理图。"""

from html import escape
from tools.project_drawing import draw as draw_project

from tools.design import CONTACTS, MODES


STYLES = """
    text { font: 17px 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif; fill: #172b42; }
    .title { font-size: 29px; font-weight: bold; }
    .section { font-size: 21px; font-weight: bold; }
    .small { font-size: 15px; fill: #44566c; }
    .tag { font-weight: bold; fill: #164e78; }
    .wire { stroke: #233b53; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; fill: none; }
    .link { stroke: #74859a; stroke-width: 1.3; stroke-dasharray: 4 4; fill: none; }
    .frame { stroke: #a4b6c7; stroke-width: 1.5; fill: #f5f8fc; }
    .terminal { stroke: #233b53; stroke-width: 1.6; fill: white; }
    .junction { fill: #233b53; }
    .divider { stroke: #bdcbd8; stroke-width: 1.3; }
"""

POLE_LEAD = 18
COIL_HALF_WIDTH = 39


class Drawing:
    def __init__(self, width, height, title, detail):
        self.width = width
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title description">',
            f'<title id="title">{escape(title)}</title><desc id="description">{escape(detail)}</desc>',
            f"<style>{STYLES}</style>",
            '<rect width="100%" height="100%" fill="white"/>',
        ]
        self.label(36, 43, title, style="title")
        self.label(36, 72, detail, style="small")
        self.wire((36, 90), (width - 36, 90), style="divider")

    def label(self, x, y, value, *, align="start", style=""):
        self.parts.append(
            f'<text x="{x}" y="{y}" text-anchor="{align}" class="{style}">{escape(value)}</text>'
        )

    def wire(self, *points, style="wire"):
        vertices = " ".join(f"{x},{y}" for x, y in points)
        self.parts.append(f'<polyline points="{vertices}" class="{style}"/>')

    def verticals(self, columns, top, bottom):
        for x in columns:
            self.wire((x, top), (x, bottom))

    def circle(self, x, y, radius, style):
        self.parts.append(f'<circle cx="{x}" cy="{y}" r="{radius}" class="{style}"/>')

    def rect(self, x, y, width, height, style):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" class="{style}"/>')

    def contact(self, x, y, *, vertical=False, closed=False):
        transform = f"translate({x} {y})" + (" rotate(90)" if vertical else "")
        path = f"M-{POLE_LEAD} 0H-7 M7 0H{POLE_LEAD} M-7 -9V9 M7 -9V9"
        if closed:
            path += " M-11 10L11 -10"
        self.parts.append(f'<path d="{path}" transform="{transform}" class="wire"/>')

    def paper_footer(self, y, note):
        self.wire((36, y), (self.width - 36, y), style="divider")
        self.label(36, y + 27, note, style="small")
        return "\n".join(self.parts + ["</svg>"])


def poles(drawing, columns, y, tag, name, *, left=True, thermal=False):
    for x in columns:
        if thermal:
            drawing.rect(x - 7, y - POLE_LEAD, 14, POLE_LEAD * 2, "wire")
        else:
            drawing.contact(x, y, vertical=True)
    drawing.wire((columns[0] - 12, y - 3), (columns[-1] + 12, y - 3), style="link")
    x = columns[0] - 27 if left else columns[-1] + 27
    align = "end" if left else "start"
    drawing.label(x, y - 3, tag, align=align, style="tag")
    drawing.label(x, y + 17, name, align=align, style="small")


def incoming(drawing, columns):
    drawing.verticals(columns, 137, 185 - POLE_LEAD)
    for x, phase in zip(columns, ("L1", "L2", "L3")):
        drawing.label(x, 120, phase, align="middle", style="tag")
        drawing.circle(x, 137, 3, "terminal")
    poles(drawing, columns, 185, "QF", "三极短路保护")


def join_phases(drawing, from_columns, to_columns, heights, end_y):
    """按每相指定的走线高度布线，实心点标记并接处。"""
    for source, destination, height in zip(from_columns, to_columns, heights):
        drawing.wire((source, height), (destination, height), (destination, end_y))
        drawing.circle(source, height, 3.4, "junction")


def earth(drawing, x, y):
    drawing.wire((x, y), (x + 40, y), (x + 40, y + 14))
    for half_width, dy in ((10, 14), (7, 19), (4, 24)):
        drawing.wire((x + 40 - half_width, y + dy), (x + 40 + half_width, y + dy))
    drawing.label(x + 56, y + 10, "PE", style="tag")


def motor(drawing, columns, y):
    center = columns[1]
    right = columns[-1] + 32
    drawing.rect(columns[0] - 32, y, right - columns[0] + 32, 86, "frame")
    for x, terminal in zip(columns, ("U", "V", "W")):
        drawing.circle(x, y, 4, "terminal")
        drawing.label(x, y + 23, terminal, align="middle")
    drawing.circle(center, y + 57, 18, "wire")
    drawing.label(center, y + 63, "M", align="middle", style="tag")
    drawing.label(center + 29, y + 63, "3~", style="small")
    earth(drawing, right, y + 48)


def draw_direct(drawing):
    columns = (355, 425, 495)
    incoming(drawing, columns)
    drawing.verticals(columns, 185 + POLE_LEAD, 273 - POLE_LEAD)
    poles(drawing, columns, 273, CONTACTS["direct"][0], "主接触器")
    drawing.verticals(columns, 273 + POLE_LEAD, 361 - POLE_LEAD)
    poles(drawing, columns, 361, "FR", "热继电器", thermal=True)
    drawing.verticals(columns, 361 + POLE_LEAD, 437)
    motor(drawing, columns, 437)


def draw_reverse(drawing):
    forward = (240, 300, 360)
    reverse = (565, 625, 685)
    forward_tag, reverse_tag = CONTACTS["reverse"]
    incoming(drawing, forward)
    drawing.verticals(forward, 185 + POLE_LEAD, 323 - POLE_LEAD)
    join_phases(drawing, forward, reverse, (228, 247, 266), 323 - POLE_LEAD)
    poles(drawing, forward, 323, forward_tag, "正转接触器")
    poles(drawing, reverse, 323, reverse_tag, "反转接触器", left=False)
    drawing.wire((379, 323), (546, 323), style="link")
    drawing.label(462, 311, "MI 机械联锁", align="middle", style="small")

    drawing.verticals(forward, 323 + POLE_LEAD, 469 - POLE_LEAD)
    # 反转支路交换 L1 和 L3，汇入同一只热继电器。
    join_phases(drawing, forward[::-1], reverse, (381, 404, 427), 323 + POLE_LEAD)
    drawing.label(530, 474, "反转支路交换 L1 与 L3", style="small")
    poles(drawing, forward, 469, "FR", "热继电器", thermal=True)
    drawing.verticals(forward, 469 + POLE_LEAD, 537)
    motor(drawing, forward, 537)


def draw_star_delta(drawing):
    line = (240, 304, 368)
    delta = (585, 649, 713)
    line_tag, star_tag, delta_tag = CONTACTS["star_delta"]
    incoming(drawing, line)
    drawing.verticals(line, 185 + POLE_LEAD, 251 - POLE_LEAD)
    poles(drawing, line, 251, "FR", "线路侧热继电器", thermal=True)
    drawing.verticals(line, 251 + POLE_LEAD, 371 - POLE_LEAD)
    join_phases(drawing, line, delta, (289, 310, 331), 371 - POLE_LEAD)
    poles(drawing, line, 371, line_tag, "主接触器")
    poles(drawing, delta, 371, delta_tag, "三角接触器", left=False)
    drawing.verticals(line, 371 + POLE_LEAD, 436)

    drawing.rect(214, 436, 202, 122, "frame")
    drawing.label(201, 480, "M  3~", align="end", style="tag")
    drawing.label(201, 504, "六端电机", align="end", style="small")
    for x, terminal in zip(line, ("U", "V", "W")):
        drawing.circle(x, 436, 4, "terminal")
        drawing.label(x + 11, 457, terminal + "1", style="small")
        drawing.circle(x, 558, 4, "terminal")
        drawing.label(x + 11, 546, terminal + "2", style="small")
        drawing.parts.append(f'<path d="M{x} 440v26 q16 8 0 16 q16 8 0 16 q16 8 0 16 v40" class="wire"/>')
    earth(drawing, 416, 511)

    drawing.verticals(line, 558, 680 - POLE_LEAD)
    # KML 把 L1/L2/L3 送至 U1/V1/W1；KMD 把同三相送至 W2/U2/V2。
    join_phases(drawing, (line[2], line[0], line[1]), delta, (583, 606, 629), 371 + POLE_LEAD)
    poles(drawing, line, 680, star_tag, "星形接触器")
    drawing.verticals(line, 680 + POLE_LEAD, 729)
    drawing.wire((line[0], 729), (line[-1], 729))
    drawing.circle(line[1], 729, 3.4, "junction")
    drawing.label(line[1], 758, "星点", align="middle", style="tag")
    drawing.label(555, 677, "三角跨接", style="tag")
    drawing.label(555, 700, "U1–W2   V1–U2   W1–V2", style="small")
    drawing.label(555, 736, f"MI 机械联锁  {star_tag} ↔ {delta_tag}", style="small")


def power_diagram(design, version=None):
    if design.get("engineering"):
        return draw_project(design["engineering"], "main", version)
    params = design["params"]
    mode = params["mode"]
    draw, height = {
        "direct": (draw_direct, 590),
        "reverse": (draw_reverse, 690),
        "star_delta": (draw_star_delta, 824),
    }[mode]
    detail = (
        f"三相 {params['voltage_v']:g} V  /  {params['power_kw']:g} kW  /  额定线电流 {design['current']:g} A"
    )
    drawing = Drawing(860, height, f"{MODES[mode]} · 主电路", detail)
    draw(drawing)
    return drawing.paper_footer(
        height - 43, "实心点为电气连接，交叉无点为跨线，虚线表示联动。图纸用于原理说明。"
    )


def draw_inputs(drawing, signals, plc):
    rail, terminal = 54, 354
    rows = range(187, 187 + 65 * len(signals), 65)
    drawing.label(36, 122, "PLC 输入", style="section")
    drawing.label(rail, 152, "输入侧供电", style="small")
    drawing.wire((rail, 162), (rail, rows[-1]))
    drawing.rect(terminal, 143, 108, rows[-1] - 117, "frame")
    drawing.label(terminal + 54, 163, plc, align="middle", style="tag")
    normally_closed = {"SB0", "FR", "KMY", "KMD"}
    for signal, y in zip(signals, rows):
        tag = signal["器件"]
        drawing.wire((rail, y), (185 - POLE_LEAD, y))
        drawing.contact(185, y, closed=tag in normally_closed)
        drawing.wire((185 + POLE_LEAD, y), (terminal, y))
        drawing.circle(rail, y, 3.4, "junction")
        drawing.circle(terminal, y, 3.4, "terminal")
        drawing.label(82, y - 17, f"{tag} · {signal['信号']}", style="small")
        drawing.label(82, y + 21, signal["有效状态"], style="small")
        drawing.label(terminal + 54, y + 6, signal["地址"], align="middle", style="tag")


def draw_coils(drawing, signals, interlock):
    supply, command, auxiliary, coil, return_rail = 519, 641, 761, 885, 983
    rows = range(281, 281 + 64 * len(signals), 64)
    drawing.label(500, 122, "接触器线圈回路", style="section")
    drawing.label(supply, 152, "控制电源", style="small")
    drawing.label(return_rail, 152, "电源返回", style="small", align="end")
    drawing.wire((supply, 161), (supply, 189 - POLE_LEAD))
    drawing.contact(supply, 189, vertical=True, closed=True)
    drawing.wire((supply, 189 + POLE_LEAD), (supply, 235 - POLE_LEAD))
    drawing.contact(supply, 235, vertical=True, closed=True)
    drawing.wire((supply, 235 + POLE_LEAD), (supply, rows[-1]))
    drawing.wire((return_rail, 161), (return_rail, rows[-1]))
    drawing.label(supply + 23, 195, "SB0 停止常闭", style="small")
    drawing.label(supply + 23, 241, "FR 过载常闭", style="small")
    for signal, y in zip(signals, rows):
        tag = signal["器件"]
        drawing.wire((supply, y), (command - POLE_LEAD, y))
        drawing.contact(command, y)
        drawing.label(command, y - 14, f"{signal['地址']} · 驱动接口", align="middle", style="small")
        if tag in interlock:
            drawing.wire((command + POLE_LEAD, y), (auxiliary - POLE_LEAD, y))
            drawing.contact(auxiliary, y, closed=True)
            drawing.label(auxiliary, y - 14, f"{interlock[tag]} 常闭", align="middle", style="small")
            drawing.wire((auxiliary + POLE_LEAD, y), (coil - COIL_HALF_WIDTH, y))
        else:
            drawing.wire((command + POLE_LEAD, y), (coil - COIL_HALF_WIDTH, y))
        drawing.rect(coil - COIL_HALF_WIDTH, y - 13, COIL_HALF_WIDTH * 2, 26, "frame")
        drawing.label(coil, y + 6, tag, align="middle", style="tag")
        drawing.wire((coil + COIL_HALF_WIDTH, y), (return_rail, y))
        drawing.circle(supply, y, 3.4, "junction")
        drawing.circle(return_rail, y, 3.4, "junction")
    return rows[-1]


def control_diagram(design, version=None):
    if design.get("engineering"):
        return draw_project(design["engineering"], "control", version)
    params = design["params"]
    mode, plc = params["mode"], params["plc"]
    inputs = [row for row in design["io"] if row["方向"] == "输入"]
    outputs = [row for row in design["io"] if row["方向"] == "输出"]
    pair = {"reverse": CONTACTS["reverse"], "star_delta": CONTACTS["star_delta"][1:]}.get(mode, ())
    height = 564 if pair else 450
    drawing = Drawing(1020, height, f"{MODES[mode]} · 控制电路", f"{plc}  /  输入信号与线圈回路")
    draw_inputs(drawing, inputs, plc)
    last_coil = draw_coils(drawing, outputs, dict(zip(pair, reversed(pair))))
    if pair:
        drawing.label(519, last_coil + 43, f"MI 机械联锁  {pair[0]} ↔ {pair[1]}", style="small")
    drawing.contact(70, height - 78)
    drawing.label(98, height - 72, "常开", style="small")
    drawing.contact(178, height - 78, closed=True)
    drawing.label(206, height - 72, "常闭", style="small")
    return drawing.paper_footer(
        height - 43, "输入反馈采用独立触点或隔离接口。驱动方式、控制电源、公共端及端子按实机核对。"
    )
