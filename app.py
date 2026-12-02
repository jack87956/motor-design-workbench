from tools.project_audit import inspect as inspect_deliverables
from tools.control_export import (
    STAGE3_CORE_FILES,
    inspect_control_deliverables,
    list_builtin_packs,
    pack_summary,
)
from tools.control_spec import normalize_spec
from tools.digital_twin import (
    advance_to_next_timer,
    highlight_circuit_svg,
    highlight_state_svg,
    init_twin,
    solve_circuit_conductance,
    step_twin,
)
from tools.control_repair import run_repair_loop
from tools.control_verify import verify_spec
from tools.deepseek_spec_proposer import DeepSeekSpecProposer
from tools.pack_drafting import analyze_pack_draft_risks, freeze_property_pack
from tools.version import sha
import copy
import csv
import html
import io
import os
import json
import zipfile
import shutil
from dataclasses import replace
from datetime import datetime
from uuid import uuid4
import streamlit as st
from agent.llm import DEFAULTS, setting
from agent.credentials import load_key, save_key
from agent.browser_key import render_browser_key
from agent.browser_tasks import (
    MAX_BROWSER_STORAGE_BYTES,
    get_browser_cache_status,
    request_clear_browser_cache,
    sync_browser_tasks,
)
from agent.loop import run_agent
from tools.design import ROOT, STAGE_LABELS
from tools.files import safe, save_upload

st.set_page_config(page_title="电气设计工作台", page_icon="⚡", layout="wide", initial_sidebar_state="expanded")
st.html(
    """
    <style>
    /* 类 ChatGPT / Antigravity 左侧任务栏 + 右侧对话主区样式 */
    .block-container {
        padding-top: 4.5rem;
        padding-bottom: 5.5rem;
    }
    [data-testid="stSidebar"] > div:first-child {
        padding-top: 0.75rem;
    }
    [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
        gap: 0.2rem;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] {
        gap: 0.15rem;
    }
    [data-testid="stSidebar"] [data-testid="stButton"] button {
        display: flex !important;
        width: 100% !important;
        border-radius: 8px;
        text-align: left !important;
        justify-content: flex-start !important;
        align-items: center !important;
        padding: 0.32rem 0.45rem;
        font-size: 0.84rem;
        line-height: 1.3;
        min-height: 2.0rem;
        overflow: hidden;
    }
    [data-testid="stSidebar"] [data-testid="stButton"] button div {
        justify-content: flex-start !important;
        text-align: left !important;
    }
    [data-testid="stSidebar"] [data-testid="stButton"] button [data-testid="stMarkdownContainer"] {
        width: 100% !important;
        text-align: left !important;
        margin-left: 0 !important;
        margin-right: auto !important;
        overflow: hidden;
    }
    [data-testid="stSidebar"] [data-testid="stButton"] button p {
        width: 100% !important;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        margin: 0;
        font-size: 0.83rem;
        text-align: left !important;
    }
    /* 新建对话主按钮居中突出 */
    [data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] {
        justify-content: center !important;
        text-align: center !important;
        font-weight: 600;
        padding: 0.48rem 0.8rem;
        min-height: 2.4rem;
    }
    [data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] div,
    [data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] p {
        justify-content: center !important;
        text-align: center !important;
    }
    /* 三列项目/版本行：第 1 列展开三角 ▾/▸ 与第 3 列删除/锁定图标居中紧凑 */
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child:nth-last-child(3) button {
        justify-content: center !important;
        text-align: center !important;
        padding: 0.18rem 0.05rem !important;
        opacity: 0.78;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child:nth-last-child(3) button div,
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child:nth-last-child(3) button p {
        justify-content: center !important;
        text-align: center !important;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child:nth-last-child(3) button p {
        font-size: 1.05rem !important;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child:nth-last-child(3) button:hover:not(:disabled) {
        opacity: 1;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child:nth-child(3) button {
        justify-content: center !important;
        text-align: center !important;
        padding: 0.18rem 0.05rem !important;
        opacity: 0.68;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child:nth-child(3) button div,
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child:nth-child(3) button p {
        justify-content: center !important;
        text-align: center !important;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child:nth-child(3) button:hover:not(:disabled) {
        opacity: 1;
        color: #ef4444;
    }
    .sidebar-brand {
        display: flex;
        align-items: center;
        gap: 0.45rem;
        font-size: 1.05rem;
        font-weight: 700;
        padding: 0.1rem 0.15rem 0.45rem 0.15rem;
    }
    .sidebar-section-gap {
        height: 0.4rem;
    }
    .ver-indent-bar {
        border-left: 1.5px solid rgba(128, 128, 128, 0.28);
        height: 1.85rem;
        margin-left: 0.85rem;
    }
    .chat-hero {
        text-align: center;
        padding: 1.8rem 1rem 1.2rem 1rem;
    }
    .chat-hero h1 {
        font-size: 1.95rem;
        font-weight: 700;
        margin-bottom: 0.4rem;
    }
    .chat-hero p {
        opacity: 0.72;
        font-size: 0.95rem;
        max-width: 42rem;
        margin: 0 auto;
    }
    .chat-topbar {
        padding-bottom: 0.5rem;
        margin-bottom: 0.65rem;
        border-bottom: 1px solid rgba(128, 128, 128, 0.18);
    }
    .chat-topbar-title {
        font-size: 1.22rem;
        font-weight: 700;
        margin: 0;
        line-height: 1.35;
    }
    .chat-topbar-sub {
        font-size: 0.82rem;
        opacity: 0.68;
        margin-top: 0.15rem;
    }
    </style>
    """
)
public_demo = (ROOT / ".streamlit" / "public-demo").is_file()
base = ROOT / "tasks"
if public_demo:
    if "visitor_session_id" not in st.session_state:
        st.session_state.visitor_session_id = uuid4().hex
    base = base / ".sessions" / st.session_state.visitor_session_id
base.mkdir(parents=True, exist_ok=True)
trash = base / ".trash"
browser_cache_status = (
    sync_browser_tasks(base, trash, st.session_state.visitor_session_id)
    if public_demo
    else None
)


def load_task_thinking(task_dir):
    """读取单个任务独立的深度思考开关（各任务完全隔离，互不影响）。"""
    prefs_file = task_dir / ".task_prefs.json"
    if prefs_file.is_file():
        try:
            data = json.loads(prefs_file.read_text(encoding="utf8"))
            return bool(data.get("thinking", False))
        except (OSError, ValueError):
            return False
    return False


def save_task_thinking(task_dir, enabled):
    """将单个任务的深度思考强度保存至任务目录内（公网模式下自动增量同步到浏览器 IndexedDB）。"""
    if task_dir.parent != base:
        return
    prefs_file = task_dir / ".task_prefs.json"
    prefs_file.write_text(
        json.dumps({"thinking": bool(enabled)}, ensure_ascii=False),
        encoding="utf8",
        newline="\n",
    )


def render_thinking_toggle(scope_key, *, task_dir=None, container=None):
    """在输入框右侧渲染按任务独立隔离的「深度思考」开关并返回当前状态。"""
    widget_key = f"think_mode::{scope_key}"
    if widget_key not in st.session_state:
        st.session_state[widget_key] = load_task_thinking(task_dir) if task_dir is not None else False
    target = container if container is not None else st
    enabled = target.toggle(
        "🧠 深度思考",
        key=widget_key,
        help="仅作用于当前任务，任务间完全独立。开启后启用 DeepSeek 思考链并放宽步数/修复预算，适合复杂无模板盲测；关闭为默认快速模式。",
    )
    if task_dir is not None and task_dir.parent == base:
        if load_task_thinking(task_dir) != bool(enabled):
            save_task_thinking(task_dir, bool(enabled))
    return bool(enabled)


def unfreeze_task_pack(task_dir, reason_note=""):
    """仅由人工点击触发：归档并移除 materials/frozen_pack.json，恢复可编辑/重草状态（AI 无权调用）。"""
    frozen_path = task_dir / "materials" / "frozen_pack.json"
    archived = None
    if frozen_path.is_file():
        hist_dir = task_dir / ".pack_history"
        hist_dir.mkdir(exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        archived = hist_dir / f"unfrozen_pack_{ts}.json"
        shutil.move(str(frozen_path), str(archived))
    if reason_note:
        with (task_dir / "task.md").open("a", encoding="utf8") as f:
            f.write("\n\n" + reason_note.strip())
    return archived


def _latest_verify_feedback(folder):
    """从运行轨迹 trace.jsonl 中提取最后一轮 verify_control_spec 的结构化失败反馈与反例。"""
    trace_file = folder / "trace.jsonl"
    if not trace_file.is_file():
        return None
    latest = None
    try:
        for line in trace_file.read_text(encoding="utf8").splitlines():
            line = line.strip()
            if not line:
                continue
            ev = json.loads(line)
            if ev.get("tool") == "verify_control_spec" and isinstance(ev.get("result"), dict):
                latest = ev["result"]
    except (OSError, ValueError):
        return None
    return latest


def _format_bytes(size_bytes):
    size = max(0, int(size_bytes or 0))
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def check_generation_key(api_key):
    if public_demo and not api_key:
        st.warning(
            "请先在左下角『⚙️ 模型与 API 设置』输入你的 DeepSeek API Key"
            "（工作台仅在当前会话使用）；不填 Key 也可直接浏览左侧全部 11 个内置示例并操作数字孪生仿真台"
        )
        return False
    return True


STAGE3_DEFAULT_PROMPTS = {
    "pack_dual_motor_seq_v1": (
        "双电机顺序启停带延时联锁与逆序停机（无模板新场景）",
        "请为一台主机 M1 与辅机 M2 设计双电机顺序启停控制逻辑（使用 Stage 3 冻结性质包 pack_dual_motor_seq_v1）。\n"
        "输入：POWER(控制电源健康)、SB0(总急停常闭健康)、FR1(M1热继电器健康)、FR2(M2热继电器健康)、SB1(M1启动按钮)、SB2(M2停止按钮)、SB3(M1停止按钮)；"
        "输出：KM1(主机接触器)、KM2(辅机接触器)。环境假设：SB1 与 SB3 为双联互锁开关不会同时按下。\n"
        "要求：\n"
        "1. 辅机 KM2 严禁在主机 KM1 未运行时单独吸合。\n"
        "2. 失电、急停或任一过载(FR1=0/FR2=0)立即同时停止 KM1 与 KM2，且复位扫描周期即使 SB1 保持为高也禁止自动重启。\n"
        "3. 待机健康且未按 SB3 时按 SB1 上升沿先启动 KM1，经至少 5000 ms 顺序延时后自动投入 KM2。\n"
        "4. 逆序停机：双机运行时单独按 SB3 禁止停 KM1；须先按 SB2 停 KM2（进入仅 KM1 保持态且不再自启 KM2），随后按 SB3 才允许停 KM1。",
    ),
    "pack_star_delta_v1": (
        "开路星三角降压启动声明式控制逻辑（Stage 3）",
        "请设计三相异步电动机开路星三角降压启动控制逻辑（使用 Stage 3 冻结性质包 pack_star_delta_v1）。\n"
        "输入：POWER、SB0、FR、SB1、KMY_FB(星接触器释放反馈，1=已释放)、KMD_FB(三角接触器释放反馈，1=已释放)；输出：KML、KMY、KMD。\n"
        "要求：KMY 与 KMD 严禁同时吸合且均依赖 KML；失电/停止/过载立即全停且复位不自启；"
        "星形加速至少 5000 ms（推荐 8000 ms）后先释放 KMY，等待 KMY_FB=1（100~2000 ms 超时停机，禁止 0 ms 误跳停），"
        "确认释放后再经至少 300 ms 开路过渡死区投入 KMD；运行中若对向反馈丢失立即停机。",
    ),
    "pack_reverse_v1": (
        "停稳换向正反转声明式控制逻辑（Stage 3）",
        "请设计停稳换向正反转控制逻辑（使用 Stage 3 冻结性质包 pack_reverse_v1）。\n"
        "输入：POWER、SB0、FR、SB1(正转)、SB2(反转)、ZS(停稳反馈)；输出：KMF、KMR。\n"
        "要求：KMF 与 KMR 严禁同时吸合，禁止运行中直接跨向换向，未停稳或双键同按禁止启动；失电/停止/过载立即全停且复位不自启。",
    ),
    "pack_direct_v1": (
        "单向直接启动声明式控制逻辑（Stage 3）",
        "请设计单向直接启动控制逻辑（使用 Stage 3 冻结性质包 pack_direct_v1）。\n"
        "输入：POWER、SB0、FR、SB1；输出：KM1。要求健康态按 SB1 上升沿自保持启动 KM1，失电/停止/过载立即停机且复位不自启。",
    ),
    "pack_plug_braking_speed_v1": (
        "单向运转与速度原则反接制动（KS + 串限流电阻 R）",
        "请为一台 15 kW / 380 V 三相异步电动机设计单向运转与速度原则反接制动控制（使用冻结性质包 pack_plug_braking_speed_v1）。\n"
        "请先调用 evaluate_plug_braking 计算制动冲击电流并确认是否需串联限流电阻 R。\n"
        "输入：POWER、SB0(急停)、FR(热继)、SB1(启动)、SB2(停机制动)、KS(速度继电器)；输出：KM1(运行)、KM2(反接制动)。\n"
        "要求：KM1 与 KM2 严格互锁且切换经 ≥300 ms 灭弧死区；运行中 KS=1 时按 SB2 投入 KM2 串电阻反接制动，KS=0 立即切除防反转；"
        "若 KS 粘连不复位须在 3000 ms 内超时强制切除；失电/急停/过载立即全停。",
    ),
    "pack_plug_braking_time_v1": (
        "单向运转与时间原则反接制动（纯定时切除、无 KS）",
        "请为一台 4 kW / 380 V 小功率三相异步电动机设计单向运转与时间原则反接制动控制（使用冻结性质包 pack_plug_braking_time_v1）。\n"
        "请先调用 evaluate_plug_braking 评估小功率工况是否可省去限流电阻 R。\n"
        "输入：POWER、SB0(急停)、FR(热继)、SB1(启动)、SB2(停机制动)；输出：KM1(运行)、KM2(反接制动)。\n"
        "要求：KM1 与 KM2 严格互锁，切换经 ≥300 ms 灭弧死区，制动定时保持约 1800 ms 后自动切除 KM2；失电/急停/过载立即全停。",
    ),
    "pack_reverse_plug_braking_v1": (
        "正反转双向串电阻反接制动（KMF/KMR/KM3 + KS_FWD/KS_REV）",
        "请为一台 15 kW / 380 V 双向主轴三相异步电动机设计正反转与双向速度原则反接制动控制（使用冻结性质包 pack_reverse_plug_braking_v1）。\n"
        "请先调用 evaluate_plug_braking 计算制动冲击电流并确定三接触器（KMF/KMR/KM3）+ 公共限流电阻 R 主回路。\n"
        "输入：POWER、SB0(急停)、FR(热继)、SB1(正转)、SB2(反转)、SB3(停机制动)、KS_FWD(正转速度触点)、KS_REV(反转速度触点)；"
        "输出：KMF(正转/反转制动)、KMR(反转/正转制动)、KM3(电阻短接)。\n"
        "要求：KMF 与 KMR 严禁同吸且经 ≥300 ms 灭弧死区；正反转全压运行时闭合 KM3 短接电阻 R，停机反接制动时断开 KM3 串入电阻限流；"
        "零速立即切除，速度触点粘连须在 3000 ms 内超时强制切除。",
    ),
}


def _read_csv_rows(path):
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def render_pack_draft_gate(task_dir, folder, meta, api_key, model_name, *, thinking=False):
    draft_path = folder / "draft_property_pack.json"
    draft = json.loads(draft_path.read_text(encoding="utf8"))
    info = meta.get("pending_pack_draft") or {}

    st.warning(
        f"等待人工审核冻结 · AI 已为新需求起草性质包草案 `{draft['pack_id']}`（当前状态：`frozen = false`，"
        f"含 {len(draft.get('requirements', []))} 条需求、{len(draft.get('properties', []))} 项形式化性质）"
    )
    st.markdown(
        f"- **性质包标题**：{draft.get('title', '')}\n"
        f"- **建议输入接口**：`{', '.join(draft.get('required_inputs', []))}`\n"
        f"- **建议输出接口**：`{', '.join(draft.get('required_outputs', []))}`\n"
        f"- **草案摘要 SHA-256**：`{(info.get('draft_sha256') or '')[:16]}`"
    )
    if draft.get("environment_assumptions"):
        st.markdown("- **环境约束**：" + "；".join(a.get("description", a["id"]) for a in draft["environment_assumptions"]))
    risks = info.get("review_risks")
    if risks is None:
        risks = analyze_pack_draft_risks(draft)
    if risks:
        st.warning(
            "⚠️ **冻结前人工语义复核提示（建议逐条确认后再冻结）**：\n"
            + "\n".join(f"- {r}" for r in risks)
        )
    if "hardware" in draft:
        hardware = draft["hardware"]
        source = hardware["supply_evidence"]
        st.subheader("待确认设备与接线")
        st.text(f"电源依据 {source['file']} · {source['quote']}")
        st.table([
            {"信号": row["signal"], "设备": f"{row['device']} {row['label']}",
             "接线": "常闭干接点" if row["contact"] == "nc" else "常开干接点"}
            for row in hardware["inputs"]
        ] + [
            {"信号": row["signal"], "设备": f"{row['device']} {row['label']}",
             "接线": "独立常闭切断 " + "、".join(row["cutoff_inputs"]) if row["cutoff_inputs"] else "独立输出支路"}
            for row in hardware["outputs"]
        ])
    st.subheader("AI 起草的验收需求条文（冻结前须人工审阅）")
    st.table([
        {
            "需求 ID": r["id"],
            "级别": r["criticality"],
            "关联性质": ", ".join(r.get("property_ids", [])),
            "需求原文": r["quote"],
        }
        for r in draft.get("requirements", [])
    ])
    draft_json = json.dumps(draft, ensure_ascii=False, indent=2)
    if task_dir.parent != base:
        st.code(draft_json, language="json")
        return

    edited_raw = st.text_area(
        "可审核或微调草案 JSON（确认后将写入 frozen=true 并锁定 SHA-256 指纹）",
        value=draft_json,
        height=260,
        key=f"draft_editor_{folder.name}",
    )

    frozen_path = task_dir / "materials" / "frozen_pack.json"
    if frozen_path.is_file():
        st.info("本任务已完成性质包冻结，可在下方对话框继续发送指令，或在左侧项目版本树中查看最新通过版本。")
        if st.button(
            "🔓 人工解锁当前冻结性质包（修订后可重新冻结）",
            key=f"unfreeze_gate_btn_{folder.name}",
            help="仅由人工触发：将当前 frozen_pack.json 归档移出，恢复草案审核与重新冻结状态（AI 永不自动解锁）。",
        ):
            unfreeze_task_pack(
                task_dir,
                reason_note="【人工操作】已手动解锁原冻结性质包，准备重新审核并冻结新版本性质包。",
            )
            st.toast("已人工解锁性质包，可微调后重新冻结", icon="🔓")
            st.rerun()
        return

    if st.button(
        "人工审核通过 · 冻结性质包并继续自动设计与验证",
        type="primary",
        key=f"freeze_btn_{folder.name}",
    ) and check_generation_key(api_key):
        try:
            candidate = json.loads(edited_raw)
            sealed = freeze_property_pack(candidate, task_dir, filename="frozen_pack.json")
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            st.error(f"性质包审核校验未通过：{exc}")
            return
        with (task_dir / "task.md").open("a", encoding="utf8") as f:
            f.write(
                f"\n\n【人工审核确认 · 性质包已冻结】pack_id=`{sealed['pack_id']}`，"
                f"SHA-256=`{sealed['pack_sha256']}`，路径=`{sealed['path']}`。"
                "请先读取 materials/frozen_pack.json 原文，再调用 list_property_packs → verify_control_spec → export_control_spec 完成控制设计、物理综合与 FX2N 编译。"
            )
        mode_note = "（深度思考模式）" if thinking else ""
        with st.spinner(f"已锁定冻结性质包，正在由智能体设计控制逻辑、综合原理图与证明 FX2N 指令表{mode_note}…"):
            run_agent(task_dir, key=api_key, model=model_name, thinking=thinking)
        rel = str(task_dir.relative_to(ROOT))
        st.session_state.pop(f"sel_ver_{rel}", None)
        st.session_state.next_task = rel
        st.rerun()


@st.cache_data(show_spinner=False, max_entries=64)
def _cached_control_audit(folder, content_hashes):
    return inspect_control_deliverables(folder)


def render_distribution(sizing):
    st.subheader("多电机分级配电与并发负载")
    cols = st.columns(4)
    cols[0].metric("最大并发台数", sizing["max_concurrent_motors"])
    cols[1].metric("持续母排电流", f"{sizing['I_bus_cont']:g} A")
    cols[2].metric("启动尖峰", f"{sizing['I_peak']:g} A")
    cols[3].metric("总进线计算电流", f"{sizing['I_calc']:g} A")
    continuous, peak = sizing["continuous_witness"], sizing["peak_witness"]
    st.caption(f"持续工况 {continuous['state']} · 启动见证 {peak['from_state']} → {peak['to_state']}")
    st.table([{
        "电机": row["id"], "额定电流": f"{row['rated_a']:g} A",
        "支路开关": row["breaker"]["spec"], "接触器": row["contactor"]["spec"],
        "热继电器": row["overload"]["spec"], "支路导线": row["wire"]["spec"],
    } for row in sizing["branches"]])
    st.markdown(f"总开关 **{sizing['main_breaker']['spec']}** · 主干导线 **{sizing['main_wire']['spec']}**")
    st.caption(sizing["main_breaker"]["basis"])


def render_twin(folder, spec, eng_model):
    norm = normalize_spec(spec)
    key = f"twin_{folder.name}"
    coil_key = f"{key}_coils"
    if key not in st.session_state:
        st.session_state[key] = init_twin(norm)
    state = st.session_state[key]
    left, right = st.columns([3, 2])
    labels = {row["id"]: row.get("label", "") for row in spec["inputs"] if isinstance(row, dict)}
    inputs = set()

    def queue_pulse(signal):
        st.session_state[f"{key}_pulse"] = signal
        st.session_state[f"{key}_input_{signal}"] = False

    with left:
        st.markdown("**输入与故障注入**")
        input_cols = st.columns(2)
        for i, signal in enumerate(norm["inputs"]):
            label = labels.get(signal)
            healthy = (signal in {"POWER", "SB0", "STOP", "ESTOP", "E_STOP"} or
                       signal.startswith(("FR", "OL", "THERMAL", "STOP_")) or
                       signal.endswith("_OK") or "健康" in (label or ""))
            with input_cols[i % 2]:
                if st.toggle(f"{signal} · {label}" if label else signal, value=healthy, key=f"{key}_input_{signal}"):
                    inputs.add(signal)
                if not healthy and (signal.startswith("SB") or signal == "RST" or "按钮" in (label or "")):
                    st.button(f"脉冲按下 {signal} (1拍)", key=f"{key}_pulse_{signal}",
                              on_click=queue_pulse, args=(signal,))
        st.caption("开关设定在下一拍采样。脉冲仅作用于一拍，下一拍恢复开关设定。")
    with right:
        st.markdown("**扫描与时钟**")
        actions = st.columns(2)
        delta = None
        if actions[0].button("▶ 单步扫描", key=f"{key}_scan"):
            delta = 0
        for i, dt in enumerate((500, 1000, 2000), 1):
            if actions[i % 2].button(f"+{dt} ms", key=f"{key}_dt{dt}"):
                delta = dt
        advance = st.button(
            "⚡ 快进至定时到期", key=f"{key}_advance",
            disabled="running" not in state.timer_states.values(),
        )
        reset = st.button("↺ 重置冷启动", key=f"{key}_reset")

    pulse = st.session_state.pop(f"{key}_pulse", None)
    applied = reset or advance or delta is not None or pulse is not None
    if reset:
        state = init_twin(norm)
        st.session_state[coil_key] = set()
    elif advance:
        state = advance_to_next_timer(norm, state, inputs)
    elif pulse is not None:
        if state.step == 0 or pulse in state.prev_inputs:
            state = step_twin(norm, state, inputs - {pulse})
        state = step_twin(norm, state, inputs | {pulse})
    elif delta is not None:
        state = step_twin(norm, state, inputs, delta)

    result = solve_circuit_conductance(
        eng_model, state.prev_inputs if state.step else inputs, norm["states"][state.state_id]["outputs"],
        previous_coils=st.session_state.get(coil_key, ()),
    )
    if applied:
        if state.history:
            event = {**state.history[-1], "coils": sorted(result["energized_coils"]),
                     "loads": sorted(result["energized_motors"] | result["energized_loads"])}
            state = replace(state, history=(*state.history[:-1], event))
        st.session_state[key] = state
        st.session_state[coil_key] = result["energized_coils"]
        st.rerun()

    st.markdown("**运行状态**")
    state_col, load_col = st.columns(2)
    state_col.metric("当前状态", state.state_id)
    load_col.metric("物理得电", "、".join(sorted(result["energized_motors"] | result["energized_loads"])) or "无")
    if state.counter_values:
        counter_cols = st.columns(min(len(state.counter_values), 4))
        for i, (cid, value) in enumerate(state.counter_values.items()):
            counter_cols[i % len(counter_cols)].metric(cid, f"{value} / {norm['counters'][cid]['preset']}")
    for tid, value in state.timer_elapsed_ms.items():
        preset = norm["timers"][tid]["preset_ms"]
        elapsed = value or 0
        progress = min(1.0, elapsed / preset) if preset else float(state.timer_states[tid] == "done")
        st.progress(progress, text=f"{tid} · {elapsed:g} / {preset:g} ms · {state.timer_states[tid]}")

    st.markdown("**状态机实时运行态势**")
    st.image(highlight_state_svg((folder / "control_state_diagram.svg").read_text(encoding="utf8"), state, norm))
    st.markdown("**主电路实时得电高亮（红 = 带电回路）**")
    st.image(highlight_circuit_svg((folder / "main_circuit.svg").read_text(encoding="utf8"), result, "main"))
    st.markdown("**控制回路实时得电与硬切故障高亮（青 = 得电回路 · 琥珀 = 常闭硬切/故障断开）**")
    st.image(highlight_circuit_svg((folder / "control_circuit.svg").read_text(encoding="utf8"), result, "control"))
    with st.expander("最近 50 拍的仿真事件"):
        if state.history:
            st.table([{
                "拍": item["step"], "推进 ms": item["dt_ms"], "输入上升": ", ".join(item["rising"]),
                "输入下降": ", ".join(item["falling"]), "转移": item["transition"] or "保持", "状态": item["state"],
                "得电线圈": ", ".join(item.get("coils", ())), "得电设备": ", ".join(item.get("loads", ())),
                "定时器": ", ".join(f"{k} {v or 0:g} ms ({item['timers'][k]})" for k, v in item["elapsed_ms"].items()),
                "计数器": ", ".join(f"{k}={v}" for k, v in item["counters"].items()),
            } for item in state.history])


def render_stage3_version(folder, meta, api_key, model_name, *, thinking=False):
    try:
        content_hashes = tuple(sha(folder / name) for name in sorted(STAGE3_CORE_FILES | {"deliverables.json"}))
    except OSError:
        errors = inspect_control_deliverables(folder)
    else:
        errors = _cached_control_audit(folder, content_hashes)
    if not errors:
        manifest = json.loads((folder / "deliverables.json").read_text(encoding="utf8"))
        if meta.get("spec_sha256") and manifest.get("spec_sha256") != meta.get("spec_sha256"):
            errors.append("运行记录与交付规格版本不符")
    if errors:
        st.error("Stage 3/4 成果独立核对失败：" + "；".join(errors))
        st.stop()

    spec = json.loads((folder / "control_spec.json").read_text(encoding="utf8"))
    pack = json.loads((folder / "property_pack.json").read_text(encoding="utf8"))
    report = json.loads((folder / "verification_report.json").read_text(encoding="utf8"))
    audit = json.loads((folder / "audit_trail.json").read_text(encoding="utf8"))
    fx2n_eq = json.loads((folder / "fx2n_equivalence.json").read_text(encoding="utf8")) if (folder / "fx2n_equivalence.json").is_file() else None
    engineering = json.loads((folder / "engineering_model.json").read_text(encoding="utf8"))

    st.success(f"Stage 3/4 五维形式化验证全部通过 · 性质包 `{pack['pack_id']}`（冻结 SHA-256 `{report['pack_sha256'][:12]}`）")
    st.warning("全链路设计初稿完成｜真实 PLC 厂家软件下载、器件选型与现场工况仍须授权工程人员核定")

    stats = report.get("stats", {})
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("性质通过", f"{sum(1 for r in report['property_results'] if r['passed'])}/{len(report['property_results'])}")
    c2.metric("需求覆盖", f"{stats.get('requirements_passed', 0)}/{stats.get('requirements_total', 0)}")
    c3.metric("修复轮次", f"{len(audit)} 轮")
    c4.metric(
        "FX2N 等价证明" if fx2n_eq else "可达符号态",
        f"{fx2n_eq['checked_transitions']} 边" if fx2n_eq else f"{stats.get('reachable_nodes', 0)} 态",
    )

    stages = meta.get("verification", {}).get("stages")
    if stages:
        st.table([{"阶段": label, "状态": "已记录" if stages.get(k) else "未验证"} for k, label in STAGE_LABELS.items()])

    tab_twin, tab_main, tab_ctrl, tab_fsm, tab_tables, tab_plc = st.tabs([
        "⚡ 交互式数字孪生仿真台",
        "主电路原理图（模型驱动）",
        "控制回路原理图（模型驱动）",
        "控制状态机图",
        "BOM / I-O / 接线表",
        "三菱 FX2N 指令表与等价证明",
    ])
    with tab_twin:
        render_twin(folder, spec, engineering)
    with tab_main:
        if (folder / "main_circuit.svg").is_file():
            st.image((folder / "main_circuit.svg").read_text(encoding="utf8"))
    with tab_ctrl:
        if (folder / "control_circuit.svg").is_file():
            st.image((folder / "control_circuit.svg").read_text(encoding="utf8"))
    with tab_fsm:
        st.image((folder / "control_state_diagram.svg").read_text(encoding="utf8"))
    with tab_tables:
        if "sizing" in engineering:
            render_distribution(engineering["sizing"])
        bom_rows = _read_csv_rows(folder / "bom.csv")
        io_rows = _read_csv_rows(folder / "io_table.csv")
        wire_rows = _read_csv_rows(folder / "wiring.csv")
        if bom_rows:
            st.markdown("**物料清单 BOM**")
            st.table(bom_rows)
        if io_rows:
            st.markdown("**PLC I/O 地址绑定表**")
            st.table(io_rows)
        if wire_rows:
            with st.expander(f"查看全部工程接线清单（共 {len(wire_rows)} 条）"):
                st.table(wire_rows)
    with tab_plc:
        if fx2n_eq and (folder / "fx2n_program.txt").is_file():
            st.success(
                f"独立 FX2N 堆栈机逐边等价性证明通过：遍历 {fx2n_eq['checked_states']} 个可达符号状态、"
                f"{fx2n_eq['checked_transitions']} 条转移边（{fx2n_eq['instruction_count']} 条有效指令），与 Stage 3 形式化语义 100% 一致。"
            )
            st.code((folder / "fx2n_program.txt").read_text(encoding="utf8"), language="text")

    st.subheader("五维独立形式化验证明细")
    st.table([
        {
            "性质 ID": r["id"],
            "维度": r["kind"],
            "结果": "通过" if r["passed"] else "失败",
            "原因码": r["reason_code"],
            "说明": r["message"],
        }
        for r in report["property_results"]
    ])

    st.subheader("需求覆盖硬门禁矩阵")
    st.table([
        {
            "需求 ID": r["id"],
            "级别": r["criticality"],
            "状态": r["status"],
            "映射性质": ", ".join(r["property_ids"]),
            "工程需求原文引用": r["quote"],
        }
        for r in report["requirement_coverage"]
    ])

    with st.expander(f"可审计迭代轨迹（共 {len(audit)} 轮：每轮规格、反例与 diff）", expanded=len(audit) > 1):
        for item in audit:
            badge = "✅ 通过" if item["passed"] else f"❌ 未通过（{', '.join(item['reason_codes'])}）"
            st.markdown(f"**第 {item['round']} 轮** · {badge} · 规格摘要 `{(item.get('spec_sha256') or '')[:12]}`")
            if item.get("pack_tamper_attempt"):
                st.error("检测到企图篡改冻结性质包副本，已被独立验证器隔离拦截。")
            if item.get("diff_from_prev") and item["diff_from_prev"] != "(initial candidate)":
                st.code(item["diff_from_prev"], language="diff")
            failed_props = (item.get("feedback") or {}).get("failed_properties") or []
            if failed_props:
                st.json(failed_props)

    with st.expander("查看最终通过验证的声明式控制规格 JSON"):
        st.code(json.dumps(spec, ensure_ascii=False, indent=2), language="json")

    st.divider()
    st.subheader("现场演示：故意注入缺陷 → 独立验证抓反例 → AI 反例自修复")
    st.caption("对当前通过验证的规格临时注入两类典型缺陷（定时器归零 + 移除复位防自启），验证通用引擎零修改检出反例并由真实模型修复，不改动原归档版本。")
    demo_key = f"fault_demo_{folder.name}"
    if st.button("一键运行：注入缺陷并由 DeepSeek 反例修复", key="btn_" + demo_key) and check_generation_key(api_key):
        broken = copy.deepcopy(spec)
        for t in broken.get("timers", []):
            t["preset_ms"] = 0
        for tr in broken.get("transitions", []):
            g = tr.get("guard", {})
            if g.get("rising"):
                r0 = g["rising"][0]
                g["rising"] = g["rising"][1:]
                g.setdefault("all_true", [])
                if r0 not in g["all_true"]:
                    g["all_true"].append(r0)
                g.pop("prev_all_true", None)
        pre = verify_spec(broken, pack)
        if pre["passed"]:
            st.warning("当前规格未包含定时器或上升沿启动，未能触发预设注入缺陷。")
        else:
            with st.spinner("独立验证器已检出注入反例，正在调用 DeepSeek 凭反例修复…"):
                req_text = (folder / "task_snapshot.md").read_text(encoding="utf8") if (folder / "task_snapshot.md").exists() else spec.get("description", "")
                proposer = DeepSeekSpecProposer(key=api_key, model=model_name, thinking=thinking)

                def seeded(*, round_idx, requirement_text, property_pack, prev_spec, feedback):
                    if round_idx == 1:
                        return copy.deepcopy(broken)
                    return proposer(
                        round_idx=round_idx,
                        requirement_text=requirement_text,
                        property_pack=property_pack,
                        prev_spec=prev_spec,
                        feedback=feedback,
                    )

                demo_res = run_repair_loop(req_text, pack, seeded, max_rounds=4)
                st.session_state[demo_key] = {"injected_codes": pre["reason_codes"], "result": demo_res}
    if demo_key in st.session_state:
        demo = st.session_state[demo_key]
        res = demo["result"]
        if res["passed"]:
            st.success(f"注入缺陷已检出（{', '.join(demo['injected_codes'])}），DeepSeek 凭反例用 {res['rounds_used'] - 1} 轮修复全部通过！")
        else:
            st.error(f"修复未在轮次上限内通过：{res['audit_trail'][-1]['reason_codes']}")
        for item in res["audit_trail"]:
            st.markdown(f"- 演示第 {item['round']} 轮：{'✅ 通过' if item['passed'] else '❌ ' + ', '.join(item['reason_codes'])}")
            if item.get("diff_from_prev") and item["diff_from_prev"] != "(initial candidate)":
                st.code(item["diff_from_prev"], language="diff")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as bundle:
        for p in folder.iterdir():
            if p.is_file():
                bundle.write(p, p.name)
    st.download_button("下载本版成果", buf.getvalue(), folder.name + ".zip", "application/zip")


def store_uploads(task, uploads):
    try:
        for upload in uploads:
            save_upload(task, upload.name, upload.getbuffer())
    except ValueError as exc:
        st.error(str(exc))
        st.stop()
    except OSError:
        st.error("资料保存失败，请检查存储空间和文件权限")
        st.stop()


def task_title(path):
    try:
        with (path / "task.md").open(encoding="utf-8-sig") as file:
            return file.readline().strip().lstrip("#").strip() or path.name
    except OSError:
        return path.name


def task_label(value):
    if value == "新建任务":
        return value
    path = safe(ROOT, value)
    title = task_title(path)
    if path.parent == ROOT / "examples":
        return "内置示例 · " + title
    return f"我的任务 · {title}（{path.name[-6:]}）"


def list_versions(task_dir):
    out = task_dir / "output"
    if not out.is_dir():
        return []
    return sorted(out.glob("*/run_meta.json"), reverse=True)


def quick_meta(meta_path):
    try:
        return json.loads(meta_path.read_text(encoding="utf8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "unknown", "message": "元数据读取失败"}


def status_icon(meta):
    if meta.get("artifact_kind") == "stage4_pack_draft":
        return "📝"
    status = meta.get("status")
    if status == "complete":
        return "✅"
    if status in ("needs_input", "needs_key"):
        return "💬"
    return "⚠️"


def short_ver_time(name):
    if len(name) >= 16 and name[4] == "-" and name[7] == "-" and name[10] in ("_", "T", "-"):
        return f"{name[5:10]} {name[11:13]}:{name[14:16]}"
    if len(name) >= 15 and name[:8].isdigit() and name[8] == "-" and name[9:15].isdigit():
        return f"{name[4:6]}-{name[6:8]} {name[9:11]}:{name[11:13]}"
    return name[:14]


def split_user_turns(task_md):
    text = (task_md or "").strip()
    if not text:
        return []
    chunks = []
    current = []
    for para in text.split("\n\n"):
        stripped = para.strip()
        if stripped.startswith("用户补充：") or stripped.startswith("【人工审核确认"):
            if current:
                chunks.append("\n\n".join(current))
                current = []
            cleaned = stripped[len("用户补充："):].strip() if stripped.startswith("用户补充：") else stripped
            current.append(cleaned)
        else:
            current.append(para)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _unpack_chat_input(val):
    if val is None:
        return "", []
    if isinstance(val, str):
        return val.strip(), []
    text = (getattr(val, "text", None) or "").strip()
    files = list(getattr(val, "files", None) or [])
    return text, files


def move_task(source, destination, name):
    src = safe(source, name)
    dst = safe(destination, name)
    if src.parent != source or dst.parent != destination or not (src / "task.md").is_file():
        raise ValueError("任务位置无效")
    if dst.exists():
        raise FileExistsError("目标位置已有同名任务")
    destination.mkdir(exist_ok=True)
    src.rename(dst)


def delete_version(task_dir, ver_name):
    if task_dir.parent != base:
        raise ValueError("内置示例版本为只读，无法删除")
    out_root = task_dir / "output"
    src = safe(out_root, ver_name)
    if src.parent != out_root or not (src / "run_meta.json").is_file():
        raise ValueError("版本路径无效")
    trash_vers = task_dir / ".trash_versions"
    trash_vers.mkdir(exist_ok=True)
    dst = safe(trash_vers, ver_name)
    if dst.exists():
        dst = safe(trash_vers, f"{ver_name}-{uuid4().hex[:4]}")
    src.rename(dst)


def restore_version(task_dir, ver_name):
    if task_dir.parent != base:
        raise ValueError("仅支持恢复个人项目版本")
    trash_vers = task_dir / ".trash_versions"
    src = safe(trash_vers, ver_name)
    if src.parent != trash_vers or not (src / "run_meta.json").is_file():
        raise ValueError("待恢复版本无效")
    out_root = task_dir / "output"
    out_root.mkdir(exist_ok=True)
    dst = safe(out_root, ver_name)
    if dst.exists():
        dst = safe(out_root, f"{ver_name}-restored-{uuid4().hex[:4]}")
    src.rename(dst)
    return dst.name


def _create_project(title, body, uploads, active_pack, run_now, api_key, model_name, *, thinking=False):
    if run_now and not check_generation_key(api_key):
        return
    prefix = "stage3-" if active_pack is not None else ""
    new_task = base / (prefix + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6])
    (new_task / "materials").mkdir(parents=True)
    final_body = body.strip()
    if active_pack is not None and active_pack["pack_id"] not in final_body:
        final_body = (
            f"【Stage 3 冻结验收性质包】：`{active_pack['pack_id']}`\n\n"
            f"{final_body}\n\n"
            "请使用 Stage 3 工具流程（list_property_packs → verify_control_spec → export_control_spec）完成无模板声明式控制逻辑设计与五维验证。"
        )
    auto_title = title.strip()
    if not auto_title:
        first_line = next((ln.strip().lstrip("#").strip() for ln in final_body.splitlines() if ln.strip()), "")
        auto_title = (first_line[:22] + ("…" if len(first_line) > 22 else "")) or "电气控制设计"
    (new_task / "task.md").write_text("# " + auto_title + "\n\n" + final_body, encoding="utf8")
    save_task_thinking(new_task, thinking)
    if uploads:
        store_uploads(new_task, uploads)
    if run_now:
        with st.chat_message("user"):
            st.markdown(final_body)
        with st.chat_message("assistant"):
            mode_note = "（深度思考模式）" if thinking else ""
            with st.spinner(f"正在由智能体读取资料、调用工具并执行多维验证{mode_note}…"):
                run_agent(new_task, key=api_key, model=model_name, thinking=thinking)
    rel = str(new_task.relative_to(ROOT))
    st.session_state["sec_open_personal"] = True
    st.session_state.setdefault("proj_open_map", {})[rel] = True
    st.session_state["_reset_new_think"] = True
    st.session_state.pop(f"sel_ver_{rel}", None)
    st.session_state.next_task = rel
    st.rerun()


def render_stage3_failure_diagnostics(task_dir, folder, meta, api_key, model_name, *, thinking=False):
    """当五维形式化验证未通过时，展示结构化失败性质与反例，并提供人工可控的续修/解锁重草出口。"""
    ver = meta.get("verification") or {}
    failed = ver.get("failed") or []
    verified = ver.get("verified") or []
    if not failed:
        return

    st.subheader("🔍 五维形式化验证未通过诊断")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("已通过性质", f"{len(verified)}/{len(verified) + len(failed)}")
    c2.metric("未通过性质", f"{len(failed)} 项")
    c3.metric("已尝试修复", f"{ver.get('rounds_used', 0)} 轮")
    c4.metric("本版推理模式", "🧠 深度思考" if meta.get("thinking") else "⚡ 快速模式")

    st.table([
        {
            "性质 ID": item.get("id", ""),
            "维度": item.get("kind", ""),
            "原因码": item.get("reason_code", ""),
            "诊断说明": item.get("message", ""),
        }
        for item in failed
    ])

    latest_fb = _latest_verify_feedback(folder) or {}
    fb_failed = latest_fb.get("failed_properties") or []
    if fb_failed:
        with st.expander("🔎 查看失败性质完整定义、修复建议与最短反例轨迹", expanded=True):
            if latest_fb.get("required_state_ids"):
                st.caption("冻结性质包引用的状态名：" + ", ".join(f"`{s}`" for s in latest_fb["required_state_ids"]))
            if latest_fb.get("required_counter_ids"):
                st.caption("冻结性质包引用的计数器：" + ", ".join(f"`{c}`" for c in latest_fb["required_counter_ids"]))
            for fp in fb_failed:
                st.markdown(f"**`{fp.get('id')}`** · `{fp.get('reason_code')}` · {fp.get('message', '')}")
                if fp.get("repair_hint"):
                    st.caption("💡 修复建议：" + fp["repair_hint"])
                if fp.get("property_spec"):
                    st.code(json.dumps(fp["property_spec"], ensure_ascii=False, indent=2), language="json")
                ce = fp.get("counterexample") or []
                if ce:
                    st.table([
                        {
                            "步": row.get("step"),
                            "转移": f"{row.get('from_state')} → {row.get('to_state')} ({row.get('transition') or '保持'})",
                            "输入=1": ", ".join(row.get("inputs") or ()),
                            "到期定时": ", ".join(row.get("expired_timers") or ()),
                            "输出=1": ", ".join(row.get("outputs") or ()),
                            "计数器": ", ".join(f"{k}={v}" for k, v in (row.get("counters") or {}).items()),
                        }
                        for row in ce
                    ])

    if task_dir.parent != base:
        return

    frozen_path = task_dir / "materials" / "frozen_pack.json"
    rel = str(task_dir.relative_to(ROOT))
    reason_summary = ", ".join(ver.get("warnings") or sorted({f.get("reason_code", "") for f in failed if f.get("reason_code")}))
    failed_ids = ", ".join(f.get("id", "") for f in failed if f.get("id"))

    st.markdown("**人工干预出口**（严格维持「AI 永不私改冻结性质包」原则，仅由人工决定续修或解锁重审）")
    col_retry, col_redraft = st.columns(2)
    if col_retry.button(
        "🧠 保持当前冻结包 · 开启深度思考再修复一轮",
        type="primary",
        key=f"diag_deep_retry_{folder.name}",
        use_container_width=True,
    ) and check_generation_key(api_key):
        save_task_thinking(task_dir, True)
        st.session_state["_pending_think_set"] = (rel, True)
        with (task_dir / "task.md").open("a", encoding="utf8") as f:
            f.write(
                f"\n\n用户补充：上一版在性质 [{failed_ids}] 上报 {reason_summary}。"
                "请先读取 materials/frozen_pack.json 完整冻结条款，保留当前冻结包不变，逐项对照反例修正控制规格并重新通过五维验证。"
            )
        with st.spinner("已为本任务开启深度思考模式，正在重新综合与验证控制规格…"):
            run_agent(task_dir, key=api_key, model=model_name, thinking=True)
        st.session_state.pop(f"sel_ver_{rel}", None)
        st.session_state.next_task = rel
        st.rerun()

    if frozen_path.is_file():
        if col_redraft.button(
            "🔓 人工解锁性质包 · 让 AI 结合报错重新起草草案",
            key=f"diag_unfreeze_redraft_{folder.name}",
            use_container_width=True,
        ) and check_generation_key(api_key):
            unfreeze_task_pack(
                task_dir,
                reason_note=(
                    f"【人工解锁重草】原冻结性质包在五维验证中持续失败（性质：{failed_ids}；原因码：{reason_summary}），"
                    "可能存在性质包条款自相矛盾或缺失 reset_on/健康前提。我已人工移除原冻结包，"
                    "请检查冲突原因并重新调用 propose_property_pack_draft 提交修正后的性质包草案（frozen=false）供我重新审核冻结。"
                ),
            )
            with st.spinner("已人工解锁原性质包，正在让智能体按失败诊断重新起草性质包草案…"):
                run_agent(task_dir, key=api_key, model=model_name, thinking=thinking)
            st.session_state.pop(f"sel_ver_{rel}", None)
            st.session_state.next_task = rel
            st.rerun()

        with st.expander("✏️ 人工解锁并手动微调当前冻结性质包 JSON"):
            cur_raw = frozen_path.read_text(encoding="utf8")
            edited_pack_raw = st.text_area(
                "编辑性质包 JSON（保存后将校验结构与语义一致性，重新锁定 SHA-256 并运行验证）",
                value=cur_raw,
                height=260,
                key=f"diag_edit_pack_{folder.name}",
            )
            if st.button(
                "保存修订 · 重新冻结并验证",
                key=f"diag_reseal_btn_{folder.name}",
            ) and check_generation_key(api_key):
                try:
                    candidate_pack = json.loads(edited_pack_raw)
                    unfreeze_task_pack(task_dir)
                    sealed = freeze_property_pack(candidate_pack, task_dir, filename="frozen_pack.json")
                except (ValueError, KeyError, json.JSONDecodeError) as exc:
                    st.error(f"修订后的性质包未通过结构与语义预检：{exc}")
                else:
                    with (task_dir / "task.md").open("a", encoding="utf8") as f:
                        f.write(
                            f"\n\n【人工审核确认 · 性质包已修订重冻结】pack_id=`{sealed['pack_id']}`，"
                            f"SHA-256=`{sealed['pack_sha256']}`，路径=`{sealed['path']}`。"
                            "请读取最新 materials/frozen_pack.json 并重新完成控制设计与五维验证。"
                        )
                    with st.spinner("已重新冻结修订后的性质包，正在设计与验证…"):
                        run_agent(task_dir, key=api_key, model=model_name, thinking=thinking)
                    st.session_state.pop(f"sel_ver_{rel}", None)
                    st.session_state.next_task = rel
                    st.rerun()


def render_version_body(task_dir, folder, meta, api_key, model_name, *, thinking=False):
    st.info(f"{status_icon(meta)} {meta['status']} · {meta['message']}")
    if (folder / "draft_property_pack.json").is_file() and meta.get("artifact_kind") == "stage4_pack_draft":
        render_pack_draft_gate(task_dir, folder, meta, api_key, model_name, thinking=thinking)
    elif meta["status"] == "complete":
        if meta.get("deliverables_schema") == 3 or (folder / "control_spec.json").exists():
            render_stage3_version(folder, meta, api_key, model_name, thinking=thinking)
        else:
            if meta.get("deliverables_schema") or (folder / "deliverables.json").exists():
                errors = inspect_deliverables(folder)
                if not errors:
                    manifest = json.loads((folder / "deliverables.json").read_text(encoding="utf8"))
                    if manifest["revision"] != meta.get("model_revision"):
                        errors.append("运行记录与交付版本不符")
                if errors:
                    st.error("成果已失效，请重新生成。" + "；".join(errors))
                    st.stop()
            st.warning("工程设计初稿生成完成｜未完成工程验收")
            stages = meta.get("verification", {}).get("stages")
            if stages:
                st.table([
                    {"阶段": label, "状态": "已记录" if stages.get(sk) else "未验证"}
                    for sk, label in STAGE_LABELS.items()
                ])
            else:
                st.caption("历史版本缺少分级验证记录")
            report = (folder / "design_report.md").read_text(encoding="utf8")
            for section in report.split("\n\n"):
                figures = {
                    "![主电路](main_circuit.svg)": "main_circuit.svg",
                    "![控制电路](control_circuit.svg)": "control_circuit.svg",
                }
                if section in figures:
                    filename = figures[section]
                    st.image((folder / filename).read_text(encoding="utf8"))
                else:
                    st.markdown(section)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as bundle:
                for p in folder.iterdir():
                    if p.is_file():
                        bundle.write(p, p.name)
            st.download_button("下载本版成果", buf.getvalue(), folder.name + ".zip", "application/zip")
    elif (meta.get("verification") or {}).get("failed"):
        render_stage3_failure_diagnostics(task_dir, folder, meta, api_key, model_name, thinking=thinking)
    trace_file = folder / "trace.jsonl"
    if trace_file.is_file():
        with st.expander("运行轨迹"):
            st.code(trace_file.read_text(encoding="utf8"), language="json")


def manage_tasks(source, items):
    recycle = source == trash
    key = "trash_batch" if recycle else "personal_batch"
    if not items:
        st.session_state.pop("purge_selection" if recycle else key, None)
        return
    with st.expander(("任务回收站" if recycle else "批量管理我的任务") + f"（{len(items)}）"):
        left, right = st.columns(2)
        if left.button("全选", key=key + "_all"):
            st.session_state[key] = items.copy()
        if right.button("取消全选", key=key + "_none"):
            st.session_state[key] = []
        if key in st.session_state:
            st.session_state[key] = [i for i in st.session_state[key] if i in items]
        picked = st.multiselect(
            "已删除任务" if recycle else "选择个人任务",
            items,
            key=key,
            format_func=task_label,
        )
        move = st.button("恢复所选任务" if recycle else "移入回收站", disabled=not picked)
        purge = False
        if recycle:
            if st.session_state.get("purge_selection") != picked:
                st.session_state.pop("purge_selection", None)
            if st.button("永久删除所选任务", disabled=not picked):
                st.session_state.purge_selection = picked.copy()
            if st.session_state.get("purge_selection"):
                st.warning("以下任务的资料和所有历史版本将被永久删除：")
                st.text("\n".join(task_label(i) for i in picked))
                purge = st.button(f"确认永久删除 {len(picked)} 项")
                if st.button("取消删除"):
                    st.session_state.pop("purge_selection", None)
                    st.rerun()
        if move or purge:
            failures = []
            finished = []
            for item in picked:
                try:
                    path = safe(ROOT, item)
                    if path.parent != source or not (path / "task.md").is_file():
                        raise ValueError("任务位置无效")
                    if purge:
                        if path.parent != trash or path != (ROOT / item).absolute():
                            raise ValueError("回收站路径无效")
                        shutil.rmtree(path)
                    else:
                        move_task(source, base if recycle else trash, path.name)
                    finished.append(item)
                except (ValueError, OSError) as exc:
                    failures.append(f"{item}：{exc}")
            st.session_state.pop("purge_selection", None)
            if failures:
                st.session_state.batch_errors = "\n".join(failures)
            if move and recycle and len(finished) == 1:
                st.session_state.next_task = str((base / safe(ROOT, finished[0]).name).relative_to(ROOT))
            st.rerun()


# ---------------- 左侧任务栏（仿 ChatGPT / Antigravity 项目 + 版本树） ----------------
personal_items = [
    str(p.relative_to(ROOT))
    for p in sorted(base.iterdir(), reverse=True)
    if p.is_dir() and (p / "task.md").is_file()
]
example_root = ROOT / "examples"
example_items = (
    [
        str(p.relative_to(ROOT))
        for p in sorted(example_root.iterdir(), reverse=True)
        if p.is_dir() and (p / "task.md").is_file()
    ]
    if example_root.is_dir()
    else []
)
choices = ["新建任务"] + personal_items + example_items
if "next_task" in st.session_state:
    st.session_state["task"] = st.session_state.pop("next_task")
if st.session_state.get("task", "新建任务") not in choices:
    st.session_state["task"] = "新建任务"
chosen = st.session_state.get("task", "新建任务")

with st.sidebar:
    st.markdown('<div class="sidebar-brand">⚡ 电气辅助设计智能体</div>', unsafe_allow_html=True)
    if st.button("＋ 新建对话", key="nav_new_chat", type="primary", use_container_width=True):
        st.session_state.next_task = "新建任务"
        st.rerun()

    if "sidebar_err" in st.session_state:
        st.error(st.session_state.pop("sidebar_err"))

    personal_title_counts = {}
    for _rel in personal_items:
        _t = task_title(safe(ROOT, _rel))
        personal_title_counts[_t] = personal_title_counts.get(_t, 0) + 1
    top_personal_expanded = set(personal_items[:2])
    proj_open_map = st.session_state.setdefault("proj_open_map", {})

    def render_sidebar_project(rel, is_personal):
        proj_path = safe(ROOT, rel)
        title = task_title(proj_path)
        display_title = (
            f"{title}·{proj_path.name[-4:]}"
            if is_personal and personal_title_counts.get(title, 0) > 1
            else title
        )
        vers = list_versions(proj_path)
        is_active_proj = chosen == rel
        if rel in proj_open_map:
            is_expanded = bool(proj_open_map[rel])
        else:
            is_expanded = bool(
                is_active_proj or (is_personal and (len(personal_items) <= 3 or rel in top_personal_expanded))
            )
        show_versions = bool(vers and is_expanded)
        icon = "📂" if show_versions else ("📁" if is_personal else "📘")
        ver_badge = f" ({len(vers)}版)" if vers else ""
        c_tgl, c_main, c_del = st.columns([0.12, 0.72, 0.16], gap="small", vertical_alignment="center")
        if vers:
            arrow = "▾" if is_expanded else "▸"
            if c_tgl.button(
                arrow,
                key=f"tgl_proj_{rel}",
                type="tertiary",
                use_container_width=True,
                help="收起版本列表" if is_expanded else "展开版本列表",
            ):
                proj_open_map[rel] = not is_expanded
                st.rerun()
        else:
            c_tgl.button(
                "·",
                key=f"tgl_empty_{rel}",
                type="tertiary",
                disabled=True,
                use_container_width=True,
                help="该项目尚无历史版本",
            )
        if c_main.button(
            f"{icon} {display_title}{ver_badge}",
            key=f"proj_{rel}",
            type="secondary" if is_active_proj else "tertiary",
            use_container_width=True,
            help=f"{title}（{proj_path.name}）",
        ):
            if vers:
                proj_open_map[rel] = True
            st.session_state.next_task = rel
            st.rerun()
        if is_personal:
            if c_del.button(
                "🗑",
                key=f"del_proj_{rel}",
                type="tertiary",
                use_container_width=True,
                help="删除此项目（移入回收站）",
            ):
                try:
                    move_task(base, trash, proj_path.name)
                except (OSError, ValueError) as exc:
                    st.session_state.sidebar_err = f"删除项目失败：{exc}"
                else:
                    proj_open_map.pop(rel, None)
                    if is_active_proj:
                        st.session_state.next_task = "新建任务"
                    st.toast(f"已将「{title}」移入回收站", icon="🗑")
                st.rerun()
        else:
            c_del.button(
                "🔒",
                key=f"lock_proj_{rel}",
                type="tertiary",
                disabled=True,
                use_container_width=True,
                help="内置只读示例不可删除",
            )

        if show_versions:
            total_v = len(vers)
            active_ver = st.session_state.get(f"sel_ver_{rel}")
            if active_ver not in {v.parent.name for v in vers}:
                active_ver = vers[0].parent.name
            for idx, v_meta_path in enumerate(vers):
                v_folder = v_meta_path.parent
                v_num = total_v - idx
                v_meta = quick_meta(v_meta_path)
                is_active_ver = is_active_proj and active_ver == v_folder.name
                v_pad, v_main, v_del = st.columns([0.12, 0.72, 0.16], gap="small", vertical_alignment="center")
                v_pad.markdown('<div class="ver-indent-bar"></div>', unsafe_allow_html=True)
                v_label = f"v{v_num} · {short_ver_time(v_folder.name)} {status_icon(v_meta)}"
                if v_main.button(
                    v_label,
                    key=f"ver_{rel}_{v_folder.name}",
                    type="secondary" if is_active_ver else "tertiary",
                    use_container_width=True,
                    help=f"{v_folder.name} · {v_meta.get('message', '')}",
                ):
                    st.session_state[f"sel_ver_{rel}"] = v_folder.name
                    st.session_state.next_task = rel
                    st.rerun()
                if is_personal:
                    if v_del.button(
                        "✕",
                        key=f"del_ver_{rel}_{v_folder.name}",
                        type="tertiary",
                        use_container_width=True,
                        help="删除此版本（可从版本回收站恢复）",
                    ):
                        try:
                            delete_version(proj_path, v_folder.name)
                        except (OSError, ValueError) as exc:
                            st.session_state.sidebar_err = f"删除版本失败：{exc}"
                        else:
                            if st.session_state.get(f"sel_ver_{rel}") == v_folder.name:
                                st.session_state.pop(f"sel_ver_{rel}", None)
                            st.toast(f"已删除版本 v{v_num}", icon="🗑")
                        st.rerun()
                else:
                    v_del.button(
                        "🔒",
                        key=f"lock_ver_{rel}_{v_folder.name}",
                        type="tertiary",
                        disabled=True,
                        use_container_width=True,
                        help="内置只读示例版本不可删除",
                    )

    st.markdown('<div class="sidebar-section-gap"></div>', unsafe_allow_html=True)
    sec_p_open = st.session_state.get("sec_open_personal", True)
    p_arrow = "▾" if sec_p_open else "▸"
    if st.button(
        f"{p_arrow} 我的项目（{len(personal_items)}）",
        key="tgl_sec_personal",
        type="tertiary",
        use_container_width=True,
        help="点击收起或展开我的项目列表",
    ):
        st.session_state["sec_open_personal"] = not sec_p_open
        st.rerun()
    if sec_p_open:
        if personal_items:
            for rel in personal_items:
                render_sidebar_project(rel, is_personal=True)
        else:
            st.caption("暂无个人项目，点击上方「新建对话」开始")

    if example_items:
        st.markdown('<div class="sidebar-section-gap"></div>', unsafe_allow_html=True)
        sec_e_open = st.session_state.get("sec_open_examples", True)
        e_arrow = "▾" if sec_e_open else "▸"
        if st.button(
            f"{e_arrow} 内置示例（{len(example_items)}）",
            key="tgl_sec_examples",
            type="tertiary",
            use_container_width=True,
            help="点击收起或展开内置示例列表",
        ):
            st.session_state["sec_open_examples"] = not sec_e_open
            st.rerun()
        if sec_e_open:
            for rel in example_items:
                render_sidebar_project(rel, is_personal=False)

    st.divider()
    with st.expander("⚙️ 模型与 API 设置", expanded=False):
        key = ""
        if public_demo:
            key = render_browser_key(st.session_state.visitor_session_id)
        elif os.name == "nt":
            with st.form("save_credential", clear_on_submit=False):
                entered_key = st.text_input("DeepSeek API Key", type="password", help="已保存的密钥会自动使用；更换时在此输入新密钥。")
                save_clicked = st.form_submit_button("保存到此电脑")
            try:
                if save_clicked and entered_key.strip():
                    save_key(entered_key)
                    if load_key() == entered_key.strip():
                        st.success("保存成功，已从 Windows 凭据管理器回读确认。")
                    else:
                        st.error("保存后未能读回相同密钥，请重新输入。")
                elif load_key():
                    st.success("本机已保存 API Key，输入框留空即可生成初稿。")
                elif save_clicked:
                    st.warning("请先输入 DeepSeek API Key，再点击保存。")
            except OSError:
                st.error("Windows 凭据管理器当前不可用，请检查系统凭据服务或配置 LLM_API_KEY。")
            else:
                if (setting("LLM_BASE_URL") or DEFAULTS["base_url"]).rstrip("/") == DEFAULTS["base_url"]:
                    key = load_key() or ""
        else:
            key = st.text_input("DeepSeek API Key", type="password").strip()
        model = st.text_input("模型", value=setting("LLM_MODEL") or DEFAULTS["model"])

    trash_items = (
        [str(p.relative_to(ROOT)) for p in sorted(trash.glob("*")) if p.is_dir() and (p / "task.md").is_file()]
        if trash.is_dir()
        else []
    )
    mgr_label = f"🗂️ 项目管理与回收站（{len(trash_items)}）" if trash_items else "🗂️ 项目管理与回收站"
    with st.expander(mgr_label, expanded=False):
        chosen = st.selectbox("打开或继续", choices, key="task", format_func=task_label)
        selected = safe(ROOT, chosen)
        if selected.parent == base and st.button("删除所选任务", help="移到本工作台的回收站，可随时恢复。"):
            try:
                move_task(base, trash, selected.name)
            except (OSError, ValueError) as exc:
                st.error(f"移入回收站失败：{exc}")
            else:
                st.session_state.next_task = "新建任务"
                st.rerun()
        if "batch_errors" in st.session_state:
            st.error(st.session_state.pop("batch_errors"))
        manage_tasks(base, personal_items)
        manage_tasks(trash, trash_items)
        if selected.parent == base:
            tv_dir = selected / ".trash_versions"
            trashed_vers = sorted(tv_dir.glob("*/run_meta.json"), reverse=True) if tv_dir.is_dir() else []
            if trashed_vers:
                st.caption(f"本项目已删版本（{len(trashed_vers)}）")
                for tv_meta in trashed_vers:
                    vname = tv_meta.parent.name
                    rc1, rc2 = st.columns([0.7, 0.3], gap="small", vertical_alignment="center")
                    rc1.caption(short_ver_time(vname))
                    if rc2.button("恢复", key=f"restore_ver_{chosen}_{vname}", type="tertiary"):
                        try:
                            restored = restore_version(selected, vname)
                        except (OSError, ValueError) as exc:
                            st.error(f"恢复版本失败：{exc}")
                        else:
                            st.session_state[f"sel_ver_{chosen}"] = restored
                            st.rerun()
        if public_demo:
            st.divider()
            cs = get_browser_cache_status(st.session_state.visitor_session_id)
            cap_mb = MAX_BROWSER_STORAGE_BYTES // (1024 * 1024)
            if cs["hydrated"]:
                st.caption(
                    f"💾 本机浏览器任务缓存：已同步 {cs['entry_count']} 项 · "
                    f"{_format_bytes(cs['total_bytes'])} / {cap_mb} MB（自动保存，无痕窗口隔离）"
                )
            else:
                st.caption("💾 本机浏览器任务缓存：正在连接本机 IndexedDB…")
            if cs["warning"]:
                st.warning(cs["warning"])
            if st.button(
                "🧹 清空本机浏览器任务缓存",
                key="btn_clear_browser_cache_arm",
                help="清除当前浏览器中持久化的全部个人任务与回收站（不影响 11 个内置示例及已保存的 API Key）。",
            ):
                st.session_state["confirm_clear_browser_cache"] = True
            if st.session_state.get("confirm_clear_browser_cache"):
                st.warning("将清空当前浏览器 IndexedDB 中的全部个人任务与回收站（内置示例与 API Key 不受影响）：")
                cc1, cc2 = st.columns(2)
                if cc1.button("确认清空本机缓存", key="btn_clear_browser_cache_confirm", type="primary"):
                    request_clear_browser_cache(base, trash, st.session_state.visitor_session_id)
                    st.session_state.pop("confirm_clear_browser_cache", None)
                    st.session_state.next_task = "新建任务"
                    st.toast("已清空本机浏览器任务缓存", icon="🧹")
                    st.rerun()
                if cc2.button("取消", key="btn_clear_browser_cache_cancel"):
                    st.session_state.pop("confirm_clear_browser_cache", None)
                    st.rerun()


# ---------------- 右侧主对话区 ----------------
if chosen == "新建任务":
    if st.session_state.pop("_reset_new_think", False):
        st.session_state.pop("think_mode::__new__", None)
    st.markdown(
        """
        <div class="chat-hero">
            <h1>⚡ 电气辅助设计智能体</h1>
            <p>直接用自然语言描述电机负载、控制流程、联锁与保护要求，自动完成多维形式化验证、原理图生成、FX2N 梯形图编译与交互式数字孪生仿真。</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    starter_cards = [
        ("⚙️ 双电机顺序启停", "主机 M1 先启、延时 5s 投辅机 M2，逆序停机联锁", "pack_dual_motor_seq_v1"),
        ("⚡ 星三角降压启动", "KMY/KMD 硬件反馈闭环与 300ms 过渡死区防短路", "pack_star_delta_v1"),
        ("🔄 停稳换向正反转", "双向接触器互锁与零速停稳反馈防反接冲击", "pack_reverse_v1"),
    ]
    scols = st.columns(3, gap="medium")
    for idx, (ctitle, cdesc, cpack) in enumerate(starter_cards):
        with scols[idx]:
            with st.container(border=True):
                st.markdown(f"**{ctitle}**")
                st.caption(cdesc)
                if st.button("使用此模板起草", key=f"starter_{cpack}", use_container_width=True):
                    st.session_state["pending_pack_pick"] = cpack
                    st.session_state["expand_create_form"] = True
                    st.rerun()

    builtin_packs = list_builtin_packs()
    pack_order = [
        "pack_plug_braking_speed_v1",
        "pack_reverse_plug_braking_v1",
        "pack_plug_braking_time_v1",
        "pack_dual_motor_seq_v1",
        "pack_star_delta_v1",
        "pack_reverse_v1",
        "pack_direct_v1",
    ]
    builtin_packs.sort(key=lambda p: pack_order.index(p["pack_id"]) if p["pack_id"] in pack_order else 99)
    pack_options = ["__auto__"] + [p["pack_id"] for p in builtin_packs]
    pack_labels = {"__auto__": "自动判断（按需求选择设计流程，必要时起草验收性质包）"}
    for p in builtin_packs:
        pack_labels[p["pack_id"]] = f"挂载冻结验证性质包 · {p['title']}（{p['pack_id']}）"

    if "pending_pack_pick" in st.session_state:
        st.session_state["create_pack_pick"] = st.session_state.pop("pending_pack_pick")
    expand_form = bool(
        st.session_state.pop("expand_create_form", False)
        or st.session_state.get("create_pack_pick", "__auto__") != "__auto__"
    )

    with st.expander("📎 高级新建：挂载冻结验收性质包 / 结构化表单草稿", expanded=expand_form):
        picked_pack_id = st.selectbox(
            "验证方式（可选，默认由智能体自动判断）",
            pack_options,
            format_func=lambda pid: pack_labels[pid],
            key="create_pack_pick",
        )
        active_pack = next((p for p in builtin_packs if p["pack_id"] == picked_pack_id), None)
        if active_pack is not None:
            ps = pack_summary(active_pack)
            with st.expander(f"查看只读冻结条款 · SHA-256 `{ps['pack_sha256'][:12]}`（{ps['property_count']} 项形式化性质）"):
                st.markdown(f"- **必需输入**：`{', '.join(ps['required_inputs'])}`\n- **必需输出**：`{', '.join(ps['required_outputs'])}`")
                if ps["environment_assumptions"]:
                    st.markdown("- **环境约束**：" + "；".join(a["description"] for a in ps["environment_assumptions"]))
                st.table([{"需求 ID": r["id"], "级别": r["criticality"], "原文条款": r["quote"]} for r in ps["requirements"]])

        default_title, default_req = STAGE3_DEFAULT_PROMPTS.get(picked_pack_id, ("", ""))
        with st.form("create"):
            title = st.text_input("任务名称", value=default_title, placeholder="例如：输送机正反转、检修柜照明与报警")
            request = st.text_area(
                "设计要求",
                value=default_req,
                height=180 if default_req else 120,
                placeholder="描述供电、PLC、输入接点、负载、动作顺序和保护要求。可附设备资料或已审核的性质包。",
            )
            uploads = st.file_uploader(
                "铭牌、参考资料或自定义冻结性质包（JSON）",
                type=["md", "txt", "csv", "pdf", "json"],
                accept_multiple_files=True,
            )
            col_save, col_run = st.columns(2)
            create = col_save.form_submit_button("保存任务")
            create_and_run = col_run.form_submit_button("保存并立即生成", type="primary")
        if (create or create_and_run) and not request.strip():
            st.warning("请填写设计要求，再保存任务。")
        if (create or create_and_run) and request.strip():
            _create_project(
                title,
                request,
                uploads,
                active_pack,
                run_now=create_and_run,
                api_key=key,
                model_name=model,
                thinking=bool(st.session_state.get("think_mode::__new__", False)),
            )

    in_col, think_col = st.columns([0.80, 0.20], gap="small", vertical_alignment="center")
    chat_val = in_col.chat_input(
        "输入你的电气控制设计需求（可点击左侧回形针附带铭牌、清单或自定义性质包 JSON）…",
        accept_file="multiple",
        file_type=["md", "txt", "csv", "pdf", "json"],
        key="new_chat_input",
    )
    new_thinking = render_thinking_toggle("__new__", container=think_col)
    chat_text, chat_files = _unpack_chat_input(chat_val)
    if chat_text or chat_files:
        _create_project(
            "",
            chat_text or "请根据已上传的设备资料生成电气控制设计方案。",
            chat_files,
            active_pack=active_pack,
            run_now=True,
            api_key=key,
            model_name=model,
            thinking=new_thinking,
        )
    st.stop()


# ---------------- 已打开项目：顶部标题栏 + 对话消息流 + 底部对话框 ----------------
task = safe(ROOT, chosen)
is_personal = task.parent == base
proj_title = task_title(task)
task_think_key = f"think_mode::{chosen}"
pending_think = st.session_state.get("_pending_think_set")
if isinstance(pending_think, tuple) and len(pending_think) == 2 and pending_think[0] == chosen:
    st.session_state.pop("_pending_think_set", None)
    st.session_state[task_think_key] = bool(pending_think[1])
if task_think_key not in st.session_state:
    st.session_state[task_think_key] = load_task_thinking(task)
current_thinking = bool(st.session_state[task_think_key])
versions = list_versions(task)
total_vers = len(versions)
active_ver_name = st.session_state.get(f"sel_ver_{chosen}")
if versions:
    if active_ver_name not in {v.parent.name for v in versions}:
        active_ver_name = versions[0].parent.name
    active_meta_path = next(v for v in versions if v.parent.name == active_ver_name)
    active_v_num = total_vers - versions.index(active_meta_path)
else:
    active_ver_name = None
    active_meta_path = None
    active_v_num = 0

material_files = sorted(p for p in (task / "materials").glob("*") if p.is_file()) if (task / "materials").is_dir() else []

# 顶部紧凑标题栏
hdr_left, hdr_mat, hdr_del = st.columns([0.62, 0.20, 0.18], gap="small", vertical_alignment="center")
with hdr_left:
    badge = "我的项目" if is_personal else "内置只读示例"
    ver_info = f" · 当前版本 v{active_v_num}/{total_vers}（{short_ver_time(active_ver_name)}）" if active_ver_name else " · 尚未生成版本"
    st.markdown(
        f'<div class="chat-topbar"><div class="chat-topbar-title">{html.escape(proj_title)}</div>'
        f'<div class="chat-topbar-sub">{badge}{ver_info}</div></div>',
        unsafe_allow_html=True,
    )
with hdr_mat:
    with st.popover(f"📎 资料({len(material_files)})", use_container_width=True):
        if material_files:
            for mf in material_files:
                st.markdown(f"- `{mf.name}`")
        else:
            st.caption("尚无附件，可在下方对话框点击回形针直接上传。")
        if not is_personal:
            st.caption("内置示例为只读；在下方对话框发送消息将自动复制为你的个人项目并生成新版本。")
with hdr_del:
    if is_personal:
        if active_ver_name:
            if st.button("🗑 删本版", key=f"top_del_ver_{chosen}_{active_ver_name}", use_container_width=True, help="删除当前正在查看的版本"):
                try:
                    delete_version(task, active_ver_name)
                except (OSError, ValueError) as exc:
                    st.error(f"删除版本失败：{exc}")
                else:
                    st.session_state.pop(f"sel_ver_{chosen}", None)
                    st.toast(f"已删除版本 v{active_v_num}", icon="🗑")
                    st.rerun()
        else:
            if st.button("🗑 删项目", key=f"top_del_proj_{chosen}", use_container_width=True, help="将此项目移入回收站"):
                try:
                    move_task(base, trash, task.name)
                except (OSError, ValueError) as exc:
                    st.error(f"移入回收站失败：{exc}")
                else:
                    st.session_state.next_task = "新建任务"
                    st.rerun()
    else:
        st.button("🔒 只读", key=f"top_lock_{chosen}", disabled=True, use_container_width=True, help="内置只读示例不可删除")

# 主体对话流（按时间正序：用户需求气泡 ↔ 智能体设计版本气泡）
user_turns = split_user_turns((task / "task.md").read_text(encoding="utf8"))
versions_chrono = list(reversed(versions))  # v1, v2, ..., vN

if user_turns:
    first_turn = user_turns[0]
    first_lines = first_turn.splitlines()
    if first_lines and first_lines[0].lstrip().startswith("#"):
        trimmed = "\n".join(first_lines[1:]).strip()
        if trimmed:
            first_turn = trimmed
    with st.chat_message("user"):
        st.markdown(first_turn)

if not versions_chrono:
    for extra_turn in user_turns[1:]:
        with st.chat_message("user"):
            st.markdown(extra_turn)
    with st.chat_message("assistant"):
        st.markdown("当前项目已保存，尚未生成设计版本。你可以直接点击下方按钮立即开始，或在底部对话框补充工况条件后发送。")
        if st.button("🚀 立即生成本版初稿", type="primary", key=f"quick_run_{chosen}") and check_generation_key(key):
            mode_note = "（深度思考模式）" if current_thinking else ""
            with st.spinner(f"正在读取资料、调用工具并记录轨迹{mode_note}…"):
                run_agent(task, key=key, model=model, thinking=current_thinking)
            st.session_state.pop(f"sel_ver_{chosen}", None)
            st.session_state.next_task = chosen
            st.rerun()
else:
    for idx, meta_path in enumerate(versions_chrono):
        v_num = idx + 1
        # 第 2 版及之后的对应用户补充消息插入在对应版本回复之前
        if idx > 0 and idx < len(user_turns):
            with st.chat_message("user"):
                st.markdown(user_turns[idx])

        folder = meta_path.parent
        meta = quick_meta(meta_path)
        is_current = folder.name == active_ver_name
        with st.chat_message("assistant"):
            vh1, vh2 = st.columns([0.86, 0.14], gap="small", vertical_alignment="center")
            think_tag = " · 🧠 深度思考" if meta.get("thinking") else ""
            vh1.markdown(f"**版本 v{v_num}** · `{folder.name}` · {status_icon(meta)} `{meta.get('status', '')}`{think_tag}")
            if is_personal:
                if vh2.button("🗑 删除", key=f"chat_del_ver_{chosen}_{folder.name}", type="tertiary", use_container_width=True, help="删除此版本"):
                    try:
                        delete_version(task, folder.name)
                    except (OSError, ValueError) as exc:
                        st.error(f"删除版本失败：{exc}")
                    else:
                        if st.session_state.get(f"sel_ver_{chosen}") == folder.name:
                            st.session_state.pop(f"sel_ver_{chosen}", None)
                        st.toast(f"已删除版本 v{v_num}", icon="🗑")
                        st.rerun()
            if is_current:
                render_version_body(task, folder, meta, key, model, thinking=current_thinking)
            else:
                st.caption(meta.get("message", ""))
                if st.button(f"展开查看 v{v_num} 完整成果", key=f"open_ver_{chosen}_{folder.name}", type="secondary"):
                    st.session_state[f"sel_ver_{chosen}"] = folder.name
                    st.rerun()

    # 若用户补充轮次多于已生成版本数，补充展示在最后
    for extra_turn in user_turns[len(versions_chrono):]:
        with st.chat_message("user"):
            st.markdown(extra_turn)

# 底部对话框 + 右侧任务级独立「深度思考」开关
placeholder_text = (
    "继续对话：补充工况条件、调整保护参数、回答追问，或附带铭牌/性质包生成新版本…"
    if is_personal
    else "继续对话：发送需求后将自动复制为你的个人项目副本并生成新版本…"
)
follow_col, follow_think_col = st.columns([0.80, 0.20], gap="small", vertical_alignment="center")
follow_val = follow_col.chat_input(
    placeholder_text,
    accept_file="multiple",
    file_type=["md", "txt", "csv", "pdf", "json"],
    key=f"chat_in_{chosen}",
)
current_thinking = render_thinking_toggle(chosen, task_dir=task, container=follow_think_col)
follow_text, follow_files = _unpack_chat_input(follow_val)
if (follow_text or follow_files) and check_generation_key(key):
    target_task = task
    if not is_personal:
        new_task = base / (task.name + "-" + uuid4().hex[:6])
        new_task.mkdir()
        if (task / "materials").is_dir():
            shutil.copytree(task / "materials", new_task / "materials")
        else:
            (new_task / "materials").mkdir()
        shutil.copyfile(task / "task.md", new_task / "task.md")
        target_task = new_task
    save_task_thinking(target_task, current_thinking)
    if follow_text:
        with (target_task / "task.md").open("a", encoding="utf8") as f:
            f.write("\n\n用户补充：" + follow_text)
    if follow_files:
        store_uploads(target_task, follow_files)
    with st.chat_message("user"):
        st.markdown(follow_text or "已追加附件，请重新生成设计方案。")
    with st.chat_message("assistant"):
        mode_note = "（深度思考模式）" if current_thinking else ""
        with st.spinner(f"正在读取资料、调用工具并记录轨迹{mode_note}…"):
            run_agent(target_task, key=key, model=model, thinking=current_thinking)
    rel = str(target_task.relative_to(ROOT))
    st.session_state.pop(f"sel_ver_{rel}", None)
    st.session_state.next_task = rel
    st.rerun()
