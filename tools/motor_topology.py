"""既有单机案例的独立拓扑约束。仅在理想导通条件下检查网络可达性。"""
from collections import defaultdict


def check_paths(parts, terminals, net_of, bindings, outputs):
    nets = defaultdict(list)
    for key, pin in terminals.items():
        nets[pin["part"]].append(net_of[key])

    def reachable(start, conducting, excluded=()):
        graph = defaultdict(set)
        for key in conducting:
            if key in excluded or len(nets[key])!=2:
                continue
            a,b = nets[key]
            graph[a].add(b)
            graph[b].add(a)
        seen, stack = set(), [start]
        while stack:
            node = stack.pop()
            if node not in seen:
                seen.add(node)
                stack.extend(graph[node]-seen)
        return seen

    errors = []
    try:
        power = [net_of[f"SUPPLY/L{i}/out"] for i in (1,2,3)]
        motor = [net_of[f"M/{phase}/in"] for phase in "UVW"]
        earth = net_of["SUPPLY/PE/out"]
        source = net_of["CONTROL/feed/out"]
        ret = net_of["CONTROL/return/in"]
        di_source = net_of["INPUT_SUPPLY/feed/out"]
    except KeyError as exc:
        return [f"{exc}: 缺少单机案例边界端子"]
    links = {k for k,p in parts.items() if p["kind"]=="terminal_link"}
    if net_of.get("M/frame/PE") not in reachable(earth,links):
        errors.append("M/frame/PE: 缺少保护导体连接")
    series = {k for k,p in parts.items() if p["kind"] in ("breaker","thermal") and p["sheet"]=="main"}
    for n,tag in enumerate(outputs):
        path = series | links | {k for k,p in parts.items() if p["device"]==tag and p["kind"]=="no" and p["sheet"]=="main"}
        for i,line in enumerate(power):
            seen = reachable(line,path)
            target = i if n==0 else 2-i
            if (seen.intersection(motor)!={motor[target]} or seen.intersection(power)!={line}
                or earth in seen or len(set(power))!=3 or len(set(motor))!=3):
                errors.append(f"{tag}/L{i+1}: 相序、相间隔离或电机连接不符")
            for device in ("QF","FR"):
                removed = [k for k in series if parts[k]["device"]==device]
                if reachable(line,path,removed).intersection(motor):
                    errors.append(f"{tag}/L{i+1}: 动力支路绕过 {device}")
    for b in bindings:
        interface, field = b["interface"], b["part"]
        if b["direction"]=="输入":
            path = links | {field}
            if (not nets[interface] or nets[interface][0] not in reachable(di_source,path)
                or nets[interface][0] in reachable(di_source,links)):
                errors.append(b["id"]+": 反馈触点与输入端接线不符")
            continue
        closed = links | {k for k,p in parts.items() if p["sheet"]=="control" and p["kind"]=="nc"} | {interface}
        coil = set(nets[field])
        powered = reachable(source,closed)
        returns = reachable(ret,links)
        if not (coil & powered and coil & returns) or powered & returns:
            errors.append(field+": 线圈控制支路或返回端不符")
        for required in ("SB0/stop","FR/trip",interface):
            if coil & reachable(source,closed,{required}):
                errors.append(field+": 支路绕过 "+required)
    return errors
