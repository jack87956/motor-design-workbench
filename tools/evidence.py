"""可回查的资料摘录。数字匹配仅表明原文包含该值。"""
import hashlib
import math
import re
import unicodedata

LABELS = dict(power_kw="额定输出功率", voltage_v="供电线电压", current_a="铭牌线电流",
              efficiency="效率", cos_phi="功率因数", delta_voltage_v="三角形额定电压",
              six_terminals="六个绕组端子可引出", reduced_start_ok="负载允许降压启动")
UNITS = {"power_kw": {"kw":1,"千瓦":1,"w":.001,"瓦":.001},
         "voltage_v":{"v":1,"伏":1}, "current_a":{"a":1,"安":1}}
NUMBER = r"(?<![\d.+\-])(?<!\d,)\d+(?:[.,]\d+)?"
DELTA = r"(?:三角形?|δ|△)(?:接法|形|额定|线电压|电压|接|为|[\s:=])*"


def norm(text):
    return unicodedata.normalize("NFKC", text).lower()


def excerpts(field, value, text):
    text = norm(text)
    units = UNITS.get(field)
    if field == "delta_voltage_v":
        units = UNITS["voltage_v"]
    if units:
        pattern = f"({NUMBER})\\s*({'|'.join(units)})(?![a-z])"
        for m in re.finditer(pattern, text):
            preceding = re.split(r"[,，。；;\n]",text[:m.start()])[-1]
            incompatible = {"current_a":r"(?:启动|起动|堵转|空载|短路|整定)电流",
                            "power_kw":r"(?:输入|峰值)功率",
                            "voltage_v":r"(?:线圈|控制|相)电压"}
            if field in incompatible and re.search(incompatible[field] + r"[为约是:=\s]*$", preceding):
                continue
            n = m[1]
            if "," in n and len(n.split(",")[1]) == 3:
                continue
            if field == "delta_voltage_v" and not (
                re.search(DELTA + "$",text[:m.start()]) or re.match(r"\s*(?:三角形?|δ|△)",text[m.end():])):
                continue
            actual = float(n.replace(",",".")) * units[m[2]]
            if value is None or math.isclose(value, actual, rel_tol=1e-10):
                yield m[0]
    elif field in ("efficiency","cos_phi"):
        label = "效率|η" if field == "efficiency" else r"功率因数|cos\s*[φφ]|cos_phi"
        for m in re.finditer(r"(?:" + label + r")\s*[:=为]?\s*(" + NUMBER + r")\s*(%)?",text):
            actual = float(m[1].replace(",",".")) / (100 if m[2] else 1)
            if value is None or math.isclose(actual,value):
                yield m[0]
    else:
        pattern = (r"(?:六|6)\s*个?(?:绕组|接线|出线)?端(?:子)?(?:都|均|全部)?(?:已|可|能)?(?:引出|接出|可引出|齐全|可用)"
                   if field == "six_terminals" else r"(?:允许|适合|可以|可采用|能够)(?:星三角|降压)(?:启动|起动)?")
        for m in re.finditer(pattern,text):
            if not re.search(r"(?:不|未确认|无法确认)$",text[:m.start()]):
                yield m[0]


def fields(params):
    result = ["power_kw","voltage_v"]
    result.extend(["efficiency","cos_phi"] if params["current_a"] is None else ["current_a"])
    if params["mode"] == "star_delta":
        result.extend(["delta_voltage_v","six_terminals","reduced_start_ok"])
    return result


def missing_evidence(params, original):
    return [LABELS[f] for f in fields(params)
            if params.get(f, True) is None or not any(excerpts(f,params.get(f),original))]


def bind(params, documents, root):
    from tools.files import safe
    supplied = params.get("evidence", {})
    required = fields(params)
    extra = sorted(supplied.keys() - set(required))
    if extra:
        raise ValueError(
            f"引文字段与所用参数不一致：多余字段 {', '.join(extra)}；本次仅允许 {', '.join(required)}"
        )
    bound, missing, correctable = {}, [], True
    for field in required:
        candidates = documents.items()
        if field in supplied:
            item = supplied[field]
            path, quote = item["file"], item["quote"]
            if path not in documents or not quote.strip() or norm(quote) not in norm(documents[path]):
                raise ValueError(f"{field} 引文、位置或文件不匹配")
            if not any(excerpts(field, params[field], documents[path])):
                raise ValueError(f"{field} 引文与资料工况不匹配")
            candidates = [(path, quote)]
        for path, text in candidates:
            match = next(excerpts(field, params[field], text), None)
            if match and params[field] is not None:
                bound[field] = dict(file=path, quote=supplied.get(field,{}).get("quote",match),
                                    sha256=hashlib.sha256(safe(root,path).read_bytes()).hexdigest())
                break
        else:
            if field in supplied:
                raise ValueError(f"{field} 引文与参数值或单位不匹配")
            missing.append(LABELS[field])
            correctable &= any(any(excerpts(field,None,t)) for t in documents.values())
    return bound, missing, correctable


def frequencies(documents):
    evidence = []
    for path, original in documents.items():
        for clause in re.split(r"[,，。；;\n]",norm(original)):
            for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:hz(?![a-z])|赫兹)",clause):
                prefix = clause[:match.start()]
                kind = ("other" if "变频" in prefix else "nameplate" if "铭牌" in prefix or "电机额定" in prefix
                        else "supply" if "供电" in prefix or "电网" in prefix else "other")
                evidence.append(dict(file=path,quote=clause.strip(),kind=kind,hz=float(match[1])))
    specific = [r for r in evidence if r["kind"] != "other"]
    matched = ({r["kind"] for r in specific} == {"supply","nameplate"}
               and len({r["hz"] for r in specific}) == 1)
    return dict(status="pass" if matched else "pending",evidence=evidence)
