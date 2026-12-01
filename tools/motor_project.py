from .motor_topology import check_paths
"""现有单机初稿到通用工程图模型的适配层。所有端子名均为功能标识。"""
from .engineering import empty_model, index, validate


def from_ir(ir):
    m = empty_model()
    for row in ir["devices"]:
        m["devices"].append(dict(id=row["器件"],label=row["器件"],bom=dict(row)))
    for device in ("SUPPLY","CONTROL","INPUT_SUPPLY"):
        m["devices"].append(dict(id=device,label=device,role="boundary"))
    m["basis"] = "初稿设计意图；功能端子名由本项目分配"
    m["pending"] = ["厂家端子定义、触点数量及连接限制", "线圈与驱动接口、输入公共端及电源形式",
                    "联锁附件适配、导线分支工艺和现场接线"]
    def part(device, name, sheet, kind, label, ports, **extra):
        key = device + "/" + name
        m["parts"].append(dict(id=key,device=device,sheet=sheet,kind=kind,label=label,**extra))
        pins = []
        for port in ports:
            pin = key + "/" + port
            m["terminals"].append(dict(id=pin,part=key,label=name+"."+port,
                                       manufacturer_terminal=None,status="待核"))
            pins.append(pin)
        return pins

    def net(key, sheet, *pins):
        m["nets"].append(dict(id=key,sheet=sheet))
        for i, pin in enumerate(pins[1:],1):
            m["wires"].append(dict(id=f"{key}/w{i}",net=key,a=pins[0],b=pin))

    outputs = ir["outputs"]
    if len(outputs) not in (1,2):
        raise ValueError("当前案例适配层支持单向及停稳换向")
    main, ctrl = "main","control"
    motor_pins = []
    poles = {}
    for i, phase in enumerate(("L1","L2","L3")):
        source, = part("SUPPLY",phase,main,"port",phase,["out"])
        qin,qout = part("QF",phase,main,"breaker","QF",["in","out"])
        fin,fout = part("FR",phase,main,"thermal","FR",["in","out"])
        motor, = part("M","UVW"[i],main,"port","UVW"[i],["in"])
        motor_pins.append(fin)
        entries = []
        for tag in outputs:
            pole_in,pole_out = part(tag,phase,main,"no",tag,["in","out"])
            entries.append(pole_in)
            poles[tag,i] = pole_out
        net("feed."+phase,main,source,qin)
        net("branch."+phase,main,qout,*entries)
        net("motor."+phase,main,fout,motor)
    for i, fin in enumerate(motor_pins):
        ends = [poles[tag, i if k == 0 else 2-i] for k,tag in enumerate(outputs)]
        net("load."+str(i+1),main,fin,*ends)
    supply_pe, = part("SUPPLY","PE",main,"port","PE",["out"])
    motor_pe, = part("M","frame",main,"port","机壳",["PE"])
    net("PE",main,supply_pe,motor_pe)
    feed, = part("CONTROL","feed",ctrl,"port","控制电源",["out"])
    ret, = part("CONTROL","return",ctrl,"port","电源返回",["in"])
    di_feed, = part("INPUT_SUPPLY","feed",ctrl,"port","输入侧供电",["out"])
    stop = part("SB0","stop",ctrl,"nc","SB0 停止常闭",["in","out"])
    trip = part("FR","trip",ctrl,"nc","FR 过载常闭",["in","out"])
    net("control.feed",ctrl,feed,stop[0])
    net("control.stop",ctrl,stop[1],trip[0])
    feed_pins, return_pins, di_pins = [trip[1]], [ret], [di_feed]
    for row in ir["io"]:
        tag, addr, direction = row["器件"], row["地址"], row["方向"]
        interface = "PLC/" + addr
        if direction == "输入":
            plc, = part("PLC",addr,ctrl,"input",addr,["signal"],address=addr)
            field = tag+"/feedback"
            contact = part(tag,"feedback",ctrl,"nc" if tag in ("SB0","FR") else "no",
                           tag+" · "+row["信号"],["in","out"])
            di_pins.append(contact[0])
            net("di."+addr,ctrl,contact[1],plc)
        else:
            driver = part("PLC",addr,ctrl,"driver",addr+" · 驱动接口",["in","out"],address=addr)
            field = tag+"/coil"
            coil = part(tag,"coil",ctrl,"coil",tag,["in","out"])
            feed_pins.append(driver[0])
            return_pins.append(coil[1])
            start = driver[1]
            for peer in outputs:
                if peer == tag:
                    continue
                aux = part(peer,"interlock",ctrl,"nc",peer+" 常闭",["in","out"])
                net("permit."+addr,ctrl,start,aux[0])
                start = aux[1]
                m["interlocks"].append(dict(id="lock."+tag,coil=field,contact=peer+"/interlock",
                                            peer=peer+"/coil",accessory="MI"))
            net("command."+addr,ctrl,start,coil[0])
        m["bindings"].append(dict(id="bind."+addr,device=tag,part=field,interface=interface,
                                  signal=tag,address=addr,direction=direction))
    net("control.permit",ctrl,*feed_pins)
    net("control.return",ctrl,*return_pins)
    net("di.feed",ctrl,*di_pins)
    return m


def check_project(m, ir):
    errors = validate(m)
    if errors:
        return errors
    devices, parts, pins = (index(m,k) for k in ("devices","parts","terminals"))
    by_pin = {w[k]:w["net"] for w in m["wires"] for k in ("a","b")}
    mapped = {(b["direction"],b["address"],b["device"],b["signal"]) for b in m["bindings"]}
    expected = {(r["方向"],r["地址"],r["器件"],r["器件"]) for r in ir["io"]}
    if mapped != expected:
        errors.append("bindings: 与控制 IR 的信号或地址不一致")
    for row in ir["devices"]:
        if devices.get(row["器件"],{}).get("bom") != row:
            errors.append(row["器件"] + ": 基础选型与控制 IR 不一致")
    declared = {(parts[r["coil"]]["device"],parts[r["peer"]]["device"]) for r in m["interlocks"]}
    needed = {(r["latch"],peer) for r in ir["transitions"] for peer in r["inhibit"] if peer in ir["outputs"]}
    if declared != needed:
        errors.append("interlocks: 与控制 IR 的对向互锁不一致")
    connected = {}
    for key, pin in pins.items():
        connected.setdefault(pin["part"],[]).append(by_pin[key])
    for key, part in parts.items():
        ports = connected.get(key,[])
        count = 1 if part["kind"] in ("input","port") else 2
        if len(ports) != count or len(set(ports)) != count:
            errors.append(key + ": 缺少功能端子或部件两端被旁路")
    for lock in m["interlocks"]:
        coil, contact = lock["coil"],lock["contact"]
        driver = next((b["interface"] for b in m["bindings"] if b["part"]==coil),None)
        # The guard must be in series between the command interface and this coil.
        upstream = set(connected.get(driver,())) & set(connected.get(contact,()))
        downstream = set(connected.get(contact,())) & set(connected.get(coil,()))
        if len(upstream | downstream) != 2 or not upstream or not downstream:
            errors.append(lock["id"] + ": 对向常闭触点未串入驱动与线圈之间")
        for net in upstream | downstream:
            if sum(n==net for n in by_pin.values()) != 2:
                errors.append(lock["id"] + ": 互锁支路存在额外连接")
    if not errors:
        errors.extend(check_paths(parts,pins,by_pin,m["bindings"],ir["outputs"]))
    return errors
