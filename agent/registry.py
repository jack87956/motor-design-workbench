import copy
from tools.site import candidate_rows
from tools.intent import interpret
from tools.design import build, validate_design, MODES, NameplateError
from tools.files import read_material, export
from tools.knowledge import retrieve
from tools.evidence import bind, frequencies
from tools.braking_calc import evaluate_plug_braking, reconcile_braking_with_documents
from tools.control_export import export_control_deliverables, list_task_packs, load_property_pack
from tools.control_hardware import DC24, DC_LOADS, check_hardware_evidence
from tools.control_repair import _feedback_payload, _json_diff
from tools.control_spec import MAX_COUNTERS, MAX_COUNTER_PRESET, canonical_hash
from tools.control_verify import verify_spec
from tools.motor_sizing import check_motor_evidence
from tools.pack_drafting import save_property_pack_draft


def prop(kind, **options):
    return dict(type=kind, **options)


STR = prop("string")
STR_LIST = prop("array", items=STR)
NUM = prop(["number", "null"])
EVIDENCE_ITEM = prop("object", properties={"file": STR, "quote": STR}, required=["file", "quote"], additionalProperties=False)
DEVICE_FIELDS = {"signal": STR, "device": STR, "label": STR}
HARDWARE_SCHEMA = prop(
    "object",
    description="24 V DC 离散控制设备与接线约束，随性质包审核冻结",
    properties={
        "profile": prop("string", enum=[DC24]),
        "supply_evidence": EVIDENCE_ITEM,
        "inputs": prop("array", items=prop(
            "object", additionalProperties=False,
            properties={**DEVICE_FIELDS, "contact": prop("string", enum=["no", "nc"])},
            required=[*DEVICE_FIELDS, "contact"],
        )),
        "outputs": prop("array", items=prop(
            "object", additionalProperties=False,
            properties={**DEVICE_FIELDS, "kind": prop("string", enum=list(DC_LOADS)), "cutoff_inputs": STR_LIST},
            required=[*DEVICE_FIELDS, "kind", "cutoff_inputs"],
        )),
    },
    required=["profile", "supply_evidence", "inputs", "outputs"],
    additionalProperties=False,
)
GUARD_SCHEMA = prop(
    "object",
    description="转移守卫条件（所有列出字段同时满足才使能）",
    properties={
        "all_true": STR_LIST,
        "all_false": STR_LIST,
        "any_true": STR_LIST,
        "any_false": STR_LIST,
        "rising": STR_LIST,
        "falling": STR_LIST,
        "prev_all_true": STR_LIST,
        "prev_all_false": STR_LIST,
        "timers_done": STR_LIST,
        "timers_running": STR_LIST,
        "timers_idle": STR_LIST,
        "counters_done": STR_LIST,
        "counters_not_done": STR_LIST,
    },
    additionalProperties=False,
)
CONTROL_SPEC_SCHEMA = prop(
    "object",
    description="声明式控制规格 Schema v1 JSON 对象",
    properties={
        "schema_version": prop("integer", enum=[1]),
        "name": STR,
        "description": STR,
        "inputs": prop(
            "array",
            items=prop("object", properties={"id": STR, "label": STR}, required=["id"], additionalProperties=True),
        ),
        "outputs": STR_LIST,
        "timers": prop(
            "array",
            items=prop(
                "object",
                properties={"id": STR, "preset_ms": prop("number", minimum=0), "description": STR},
                required=["id", "preset_ms"],
                additionalProperties=True,
            ),
        ),
        "counters": prop("array", maxItems=MAX_COUNTERS, items=prop(
            "object", properties={"id": STR, "preset": prop("integer", minimum=1, maximum=MAX_COUNTER_PRESET),
                                  "description": STR},
            required=["id", "preset"], additionalProperties=False,
        )),
        "states": prop(
            "array",
            items=prop(
                "object",
                properties={"id": STR, "outputs": STR_LIST, "active_timers": STR_LIST},
                required=["id", "outputs"],
                additionalProperties=False,
            ),
        ),
        "initial_state": STR,
        "transitions": prop(
            "array",
            items=prop(
                "object",
                properties={
                    "id": STR,
                    "from": {"oneOf": [STR, STR_LIST]},
                    "to": STR,
                    "priority": prop("integer"),
                    "reset_timers": STR_LIST,
                    "inc_counters": STR_LIST,
                    "reset_counters": STR_LIST,
                    "guard": GUARD_SCHEMA,
                },
                required=["id", "from", "to", "priority", "guard"],
                additionalProperties=False,
            ),
        ),
    },
    required=["schema_version", "name", "inputs", "outputs", "states", "initial_state", "transitions"],
    additionalProperties=False,
)
EXPR_OBJ = prop(
    "object",
    description="单键布尔谓词字典。输入与输出支持 input/prev_input/rising_input/falling_input 及 output/prev_output/rising_output/falling_output。计数谓词为 counter_done: ID、counter_eq: [ID, 数值]、counter_at_least: [ID, 数值]。定时器支持 timer_done、timer_running、timer_idle。组合用 not、and、or、implies、not_both、at_most_one，另支持 all_outputs_off、state_is、const。严禁使用 guard 关键字（any_true/all_true/all_false/prev_all_true/any_of_state），多按键互斥请用 at_most_one。",
)
PROPERTY_PACK_DRAFT_SCHEMA = prop(
    "object",
    description="未冻结验收性质包草案 Schema v1 JSON 对象（系统强制 frozen=false，待人工冻结）",
    properties={
        "schema_version": prop("integer", enum=[1]),
        "pack_id": STR,
        "title": STR,
        "frozen": prop("boolean"),
        "required_inputs": STR_LIST,
        "required_outputs": STR_LIST,
        "hardware": HARDWARE_SCHEMA,
        "braking": prop(
            "object",
            description="可选反接制动主回路与电阻决策配置（由 evaluate_plug_braking 计算后填入）",
            properties={
                "mode": prop("string", enum=["unidirectional", "bidirectional"]),
                "principle": prop("string", enum=["speed", "time"]),
                "resistor": prop("boolean"),
                "resistor_ohm_ref": NUM,
                "basis": STR,
            },
            required=["mode", "principle", "resistor"],
            additionalProperties=False,
        ),
        "motors": prop("array", minItems=1, items=prop(
            "object",
            properties={"id": STR, "outputs": STR_LIST, "power_kw": prop("number"), "voltage_v": prop("number"),
                        "current_a": NUM, "efficiency": NUM, "cos_phi": NUM, "start_factor": prop("number"),
                        "evidence": EVIDENCE_ITEM},
            required=["id", "outputs", "power_kw", "voltage_v", "start_factor", "evidence"],
            additionalProperties=False,
        )),
        "environment_assumptions": prop(
            "array",
            items=prop(
                "object",
                properties={"id": STR, "description": STR, "expr": EXPR_OBJ},
                required=["id", "expr"],
                additionalProperties=True,
            ),
        ),
        "requirements": prop(
            "array",
            items=prop(
                "object",
                properties={
                    "id": STR,
                    "criticality": prop("string", enum=["safety", "timing", "functional"]),
                    "quote": STR,
                    "property_ids": STR_LIST,
                },
                required=["id", "criticality", "quote", "property_ids"],
                additionalProperties=True,
            ),
        ),
        "properties": prop(
            "array",
            items=prop(
                "object",
                properties={
                    "id": STR,
                    "kind": prop("string", enum=["safety", "initial", "reachability", "response", "timing"]),
                    "description": STR,
                    "check_initial": prop("boolean"),
                    "expr": EXPR_OBJ,
                    "target": EXPR_OBJ,
                    "when": EXPR_OBJ,
                    "trigger": EXPR_OBJ,
                    "hold_assumptions": EXPR_OBJ,
                    "must_reach": EXPR_OBJ,
                    "max_steps": prop("integer", minimum=1),
                    "subtype": prop("string", enum=["min_delay_between", "max_timeout_to"]),
                    "from_event": EXPR_OBJ,
                    "to_event": EXPR_OBJ,
                    "while_assumptions": EXPR_OBJ,
                    "reset_on": EXPR_OBJ,
                    "min_ms": prop("integer", minimum=1),
                    "max_ms": prop("integer", minimum=1),
                },
                required=["id", "kind"],
                additionalProperties=True,
            ),
        ),
    },
    required=["schema_version", "pack_id", "title", "required_inputs", "required_outputs", "requirements", "properties"],
    additionalProperties=True,
)
EVIDENCE_FIELDS = ("power_kw", "voltage_v", "current_a", "efficiency", "cos_phi",
                   "delta_voltage_v", "six_terminals", "reduced_start_ok")
SPECS = {
    "compare_start_methods": ("只读比较启动工况", {}),
    "evaluate_plug_braking": (
        "计算反接制动额定电流、未限流尖峰电流（约 2×I_start），确定性判别是否需串联限流电阻 R 并推荐单向/双向主回路拓扑；未知可空数值传 null",
        dict(
            power_kw=prop("number"),
            voltage_v=prop("number"),
            current_a=NUM,
            efficiency=NUM,
            cos_phi=NUM,
            start_factor=prop("number"),
            bidirectional=prop("boolean"),
            control_principle=prop("string", enum=["speed", "time"]),
            duty=prop("string", enum=["normal", "frequent"]),
            resistor_preference=prop("string", enum=["auto", "with_resistor", "without_resistor"]),
        ),
    ),
    "list_files": ("列出本次资料", {}),
    "read_file": (
        "分段读取 task.md 或 list_files 返回的资料，offset 为字符位置（首段为 0；不要用于读取知识库文件）",
        {"path": STR, "offset": prop("integer", minimum=0)},
    ),
    "retrieve_knowledge": ("中文 BM25 检索", {"query": STR}),
    "prepare_design": (
        "保存参数，调用确定性计算、选型、I/O、逻辑生成工具，返回摘要；未知可空数值用 null",
        dict(
            mode=prop("string", enum=list(MODES)),
            plc=prop("string", enum=["FX2N", "S7-1200"]),
            power_kw=prop("number"),
            voltage_v=prop("number"),
            current_a=NUM,
            efficiency=NUM,
            cos_phi=NUM,
            six_terminals=prop("boolean"),
            delta_voltage_v=NUM,
            reduced_start_ok=prop("boolean"),
            source=STR,
            evidence=prop(
                "object",
                description="可选原文摘录，仅填写本次实际使用的参数字段（常规为 power_kw、voltage_v、current_a；估算时加 efficiency、cos_phi；星三角加 delta_voltage_v、six_terminals、reduced_start_ok；严禁填入 mode 或 plc）",
                properties={field: EVIDENCE_ITEM for field in EVIDENCE_FIELDS},
                additionalProperties=False,
            ),
        ),
    ),
    "validate_design": ("校验当前设计", {}),
    "export_design_files": ("导出通过校验的本版成果", {"note": STR}),
    "list_property_packs": (
        "列出可用的只读冻结 Stage 3 工程验收性质包（含内置包与任务上传的自定义 JSON 性质包）",
        {},
    ),
    "propose_property_pack_draft": (
        "针对无匹配冻结性质包的全新离散电气控制需求，起草性质与设备接线约束，提交预检后暂停并等待人工审核冻结",
        {"pack": PROPERTY_PACK_DRAFT_SCHEMA},
    ),
    "verify_control_spec": (
        "使用 Stage 3 独立五维形式化验证器校验候选声明式控制规格 JSON，返回验证结论与反例轨迹，并记录审计轨迹",
        {
            "pack_id": prop("string", description="目标冻结性质包 pack_id（或 materials/ 中的自定义性质包路径）"),
            "spec": CONTROL_SPEC_SCHEMA,
        },
    ),
    "export_control_spec": (
        "导出已通过 Stage 3 五维验证的声明式控制规格、状态机 SVG 图、验证报告与审计轨迹",
        {"note": STR},
    ),
    "finish": (
        "缺参数、超范围或拒绝时结束并向用户解释",
        {"status": prop("string", enum=["needs_input", "unsupported", "refused"]), "message": STR},
    ),
}


def schemas():
    return [
        dict(
            type="function",
            function=dict(
                name=n,
                description=desc,
                parameters=dict(type="object", properties=p, required=[key for key in p if key != "evidence"], additionalProperties=False),
            ),
        )
        for n, (desc, p) in SPECS.items()
    ]


class Registry:
    def __init__(self, root, folder):
        self.root, self.folder = root, folder
        self.design = self.validation = self.status = None
        self.message = ""
        self.parent_revision = None
        self.read = set()
        self.offsets = {}
        self.failures = 0
        self.evidence_errors = 0
        self.stage3_spec = None
        self.stage3_pack = None
        self.stage3_pack_ref = None
        self.stage3_report = None
        self.stage3_audit_trail = []
        self.stage3_prev_spec = None
        self.stage3_failures = 0
        self.pending_pack_draft = None
        self.braking_eval = None

    def materials(self):
        return sorted(
            p.relative_to(self.root).as_posix() for p in (self.root / "materials").rglob("*") if p.is_file()
        )

    def _nameplate_documents(self):
        docs = {"task.md": read_material(self.root, "task.md")}
        for path in self.materials():
            if not any(word in path for word in ("选型", "手册", "目录")) and not path.lower().endswith(".json"):
                try:
                    docs[path] = read_material(self.root, path)
                except (OSError, ValueError):
                    continue
        return docs

    def execute(self, name, args):
        from jsonschema import validate

        spec = next(s["function"] for s in schemas() if s["function"]["name"] == name)
        validate(args, spec["parameters"])
        if self.status:
            raise ValueError("本轮已结束")
        if name == "compare_start_methods":
            return dict(direct="全压直接启动，须核对电源允许的启动电流和负载启动转矩。",
                        star_delta="开路星三角要求三角额定电压匹配、绕组六端可引出，负载适于降压启动；需核对切换条件。")
        if name == "evaluate_plug_braking":
            res = evaluate_plug_braking(**args)
            raw_eval = {"args": copy.deepcopy(args), "result": copy.deepcopy(res)}
            self.braking_eval = raw_eval
            rec = reconcile_braking_with_documents(raw_eval, self._nameplate_documents())
            if not rec["verified"]:
                res = {**res, "nameplate_check": {"verified": False, "reason": rec["reason"]}}
            elif rec["conflict"] is not None:
                res = {**res, "nameplate_check": {"verified": True, "conflict": rec["conflict"]}}
            return res
        if name == "list_files":
            return ["task.md", *self.materials()]
        if name == "read_file":
            path = args["path"]
            content = read_material(self.root, path)
            offset = args["offset"]
            end = offset + 6000
            if offset != self.offsets.get(path, 0) and path not in self.read:
                raise ValueError("请从上一段返回的 next_offset 继续读取")
            self.offsets[path] = min(end, len(content))
            if end >= len(content):
                self.read.add(path)
            return dict(text=content[offset:end], next_offset=end if end < len(content) else None)
        if name == "retrieve_knowledge":
            return retrieve(args["query"]) or {"message": "未找到依据"}
        if name == "prepare_design":
            self.design = self.validation = None
            if set(self.materials()) - self.read:
                raise ValueError("请先读取所有资料")
            originals = [read_material(self.root, "task.md")]
            intent = interpret(originals[0])
            if intent["refusal"]:
                self.status, self.message = "refused", "需要保留短路与过载保护"
                return self.message
            template = intent["template"]
            if template in ("unsupported", "ambiguous"):
                self.status = "unsupported" if template == "unsupported" else "needs_input"
                self.message = "当前模板无法覆盖此组合" if self.status == "unsupported" else "请明确方向控制和启动方法"
                return self.message
            if args["mode"] != template:
                raise ValueError(f"所选模板与 task.md 不符，需求对应 {template}")
            documents = {"task.md": originals[0]}
            documents.update({path:read_material(self.root,path) for path in self.materials()
                              if not any(word in path for word in ("选型","手册","目录"))})
            try:
                bound, missing, retry = bind(args, documents, self.root)
            except ValueError as exc:
                self.evidence_errors += 1
                if self.evidence_errors >= 2:
                    self.status, self.message = "needs_input", str(exc)
                raise
            if missing:
                self.evidence_errors += 1
                self.message = "请核对资料中的数值、单位或补充：" + "、".join(missing)
                if retry and self.evidence_errors == 1:
                    raise ValueError(self.message)
                self.status = "needs_input"
                return self.message
            try:
                self.design = build(args)
            except NameplateError as exc:
                self.status, self.message = "needs_input", str(exc)
                return self.message
            self.design["parent_revision"] = self.parent_revision
            self.design["site_candidates"] = [
                item for path in self.materials() if path.lower().endswith(".csv")
                for item in candidate_rows(read_material(self.root,path),path)]
            self.design["evidence"] = bound
            self.design["frequency"] = frequencies(documents)
            self.design["intent"] = intent
            return dict(current_a=self.design["current"], logic=self.design["logic"], basis=args["source"])
        if name == "finish":
            self.status, self.message = args["status"], args["message"]
            return self.message
        if name == "list_property_packs":
            return list_task_packs(self.root)
        if name == "propose_property_pack_draft":
            info = save_property_pack_draft(args["pack"], self.folder, task_root=self.root)
            self.pending_pack_draft = info
            self.status = "needs_input"
            risks = info.get("review_risks") or []
            risk_note = f"；语义复核提示 {len(risks)} 条（请在冻结前逐条确认）" if risks else ""
            self.message = (
                f"已生成验收性质包草案 {info['pack_id']}（共 {info['property_count']} 项形式化性质，frozen=false{risk_note}），"
                "请人工审核并点击冻结按钮后继续自动设计与验证。"
            )
            return info
        if name == "verify_control_spec":
            pack = copy.deepcopy(load_property_pack(args["pack_id"], self.root))
            check_hardware_evidence(pack, self.root)
            check_motor_evidence(pack, self.root)
            expected_pack_sha = canonical_hash(pack)
            candidate = copy.deepcopy(args["spec"])
            report = verify_spec(candidate, pack)
            round_idx = len(self.stage3_audit_trail) + 1
            spec_sha = canonical_hash(candidate) if isinstance(candidate, dict) else None
            feedback = _feedback_payload(report, pack)
            self.stage3_audit_trail.append({
                "round": round_idx,
                "spec_sha256": spec_sha,
                "pack_sha256": expected_pack_sha,
                "pack_tamper_attempt": False,
                "passed": report["passed"],
                "reason_codes": report["reason_codes"],
                "diff_from_prev": _json_diff(self.stage3_prev_spec, candidate),
                "candidate_spec": candidate,
                "feedback": feedback,
                "stats": report.get("stats"),
            })
            self.stage3_prev_spec = copy.deepcopy(candidate)
            self.stage3_spec = candidate
            self.stage3_pack = pack
            self.stage3_pack_ref = args["pack_id"]
            self.stage3_report = report
            if not report["passed"]:
                self.stage3_failures += 1
                if self.stage3_failures >= 5:
                    self.status = "needs_input"
                    self.message = "声明式控制规格连续五轮未通过独立五维验证：" + ", ".join(report["reason_codes"])
            return {
                "round": round_idx,
                "pack_id": pack["pack_id"],
                "pack_sha256": expected_pack_sha,
                "spec_sha256": spec_sha,
                **feedback,
                "stats": report.get("stats"),
            }
        if name == "export_control_spec":
            if not self.stage3_spec or not self.stage3_pack or not self.stage3_report:
                raise ValueError("请先调用 verify_control_spec 完成独立五维验证")
            if not self.stage3_report["passed"]:
                raise ValueError("当前控制规格未通过独立五维验证，请先根据反例修复并重新验证")
            effective_braking_eval = self.braking_eval
            if effective_braking_eval is not None and "motors" not in self.stage3_pack:
                rec = reconcile_braking_with_documents(effective_braking_eval, self._nameplate_documents())
                effective_braking_eval = rec["braking_eval"] if rec["verified"] else None
            export_control_deliverables(
                self.folder,
                self.stage3_spec,
                self.stage3_pack,
                self.stage3_report,
                self.stage3_audit_trail,
                note=args["note"],
                braking_eval=effective_braking_eval,
                task_root=self.root,
            )
            self.status, self.message = "complete", "本版控制规格已通过验证，原理图、清单及 FX2N 指令表已导出"
            return self.message
        if self.design is None:
            raise ValueError("请先调用 prepare_design")
        if name == "validate_design":
            self.validation = validate_design(self.design)
            if not self.validation["passed"]:
                self.failures += 1
                if self.failures >= 3:
                    self.status = "validation_failed"
                    self.message = "两次修正后仍未通过校验"
            return self.validation
        export(self.folder, self.design, self.validation, args["note"])
        self.status = "complete"
        self.message = "本版设计初稿已生成"
        return self.message
