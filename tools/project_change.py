"""从一个已校核版本派生新的离线工程修订。"""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from .design import build, validate_design
from .engineering import TABLES, index, load_model
from .files import dump, export
from .project_audit import inspect
from .version import snapshot


def differences(before, after):
    changed = {}
    for table in TABLES:
        old, new = index(before,table), index(after,table)
        for key in sorted(old.keys() | new.keys()):
            if old.get(key)!=new.get(key):
                changed.setdefault(table,{})[key] = {"before":old.get(key),"after":new.get(key)}
    for key in sorted((before.keys() | after.keys())-set(TABLES)):
        if before.get(key)!=after.get(key):
            changed.setdefault("attributes",{})[key] = {"before":before.get(key),"after":after.get(key)}
    affected = {table:set(changed.get(table,{})) for table in TABLES}
    for m in (before,after):
        for part in m["parts"]:
            if part["device"] in changed.get("devices",{}):
                affected["parts"].add(part["id"])
        for p in m["terminals"]:
            if p["part"] in affected["parts"]:
                affected["terminals"].add(p["id"])
        for w in m["wires"]:
            if (w["id"] in affected["wires"] or w["net"] in changed.get("nets",{})
                or {w["a"],w["b"]} & affected["terminals"]):
                affected["wires"].add(w["id"])
                affected["nets"].add(w["net"])
                affected["terminals"].update((w["a"],w["b"]))
        affected["parts"].update(p["part"] for p in m["terminals"] if p["id"] in affected["terminals"])
        affected["devices"].update(p["device"] for p in m["parts"] if p["id"] in affected["parts"])
        for b in m["bindings"]:
            if {b["part"],b["interface"]} & affected["parts"]:
                affected["bindings"].add(b["id"])
        for r in m["interlocks"]:
            if {r["peer"],r["contact"],r["coil"]} & affected["parts"]:
                affected["interlocks"].add(r["id"])
    return dict(changes=changed,review_objects={k:sorted(v) for k,v in affected.items() if v})


def revise(source, edited, destination):
    source, destination = Path(source), Path(destination)
    errors = inspect(source)
    if errors:
        raise ValueError("基线成果失效："+"；".join(errors))
    prior = json.loads((source/"design_model.json").read_text(encoding="utf8"))
    m = load_model(Path(edited).read_text(encoding="utf-8-sig"))
    diff = differences(prior["engineering"],m)
    if not diff["changes"]:
        raise ValueError("没有工程变更")
    d = build(prior["params"])
    if d["ir"] != prior["ir"]:
        raise ValueError("当前运行代码与基线控制 IR 不兼容，需重新生成基线")
    for key in ("intent","evidence","site_candidates","frequency"):
        if prior.get(key) is not None:
            d[key] = prior[key]
    d.update(engineering=m,parent_revision=prior["revision"])
    v = validate_design(d)
    if not v["passed"]:
        failures = [r for r in v["rules"] if r["status"]=="fail"]
        raise ValueError("工程变更未通过："+json.dumps(failures,ensure_ascii=False))
    if destination.exists():
        raise ValueError("请使用新的版本目录")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp)/"version"
        folder.mkdir()
        export(folder,d,v,"工程变更，详见 change_set.json")
        manifest = json.loads((folder/"deliverables.json").read_text(encoding="utf8"))
        diff.update(parent_revision=prior["revision"],revision=manifest["revision"],
                    regenerated=sorted(manifest["files"]),
                    pending=["实际接线、电气功能及变更影响须重新工程复核"])
        dump(folder/"change_set.json",diff)
        manifest["change_set_sha256"] = hashlib.sha256((folder/"change_set.json").read_bytes()).hexdigest()
        dump(folder/"deliverables.json",manifest)
        dump(folder/"run_meta.json",dict(**snapshot(), version=destination.name,mode="offline_edit",status="complete",
             message="工程变更版本已生成",parent_revision=prior["revision"],model_revision=manifest["revision"],
             deliverables_schema=1,verification={"stages":v["stages"]}))
        (folder/"trace.jsonl").write_text(json.dumps({"operation":"revise","parent":prior["revision"]})+"\n",encoding="utf8")
        errors = inspect(folder)
        if errors:
            raise ValueError("交付校核失败："+"；".join(errors))
        folder.rename(destination)
    return diff
