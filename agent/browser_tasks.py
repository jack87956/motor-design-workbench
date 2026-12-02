"""Browser-side IndexedDB persistence for public-demo visitor tasks and trash.

Mirrors the visitor's ephemeral session workspace (`tasks/.sessions/<id>/`)
into their own browser's IndexedDB using per-task deflated ZIP snapshots:
- Hydration guard: never issues delete mutations until the browser reports
  initial hydration complete for the current session.
- Incremental sync: hashes each task directory and only pushes changed or
  removed entries when mutations occur (zero overhead during Digital Twin clicks).
- Strict isolation & safety: never touches API keys or built-in examples,
  validates all hydrated paths against Zip-Slip / symlinks, and enforces a
  50 MB per-browser storage ceiling.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import os
import re
import shutil
import zipfile
from pathlib import Path
from uuid import uuid4

import streamlit as st

from tools.files import safe

MAX_BROWSER_STORAGE_BYTES = 50 * 1024 * 1024  # 50 MB per browser
MAX_SINGLE_ENTRY_RAW_BYTES = 25 * 1024 * 1024  # 25 MB uncompressed per task
MAX_SINGLE_FILE_BYTES = 10 * 1024 * 1024  # 10 MB per file
MAX_FILES_PER_ENTRY = 500

_ENTRY_ID_RE = re.compile(r"^(active|trash)/([A-Za-z0-9._-]+)$")
_FIXED_ZIP_DATE = (2026, 1, 1, 0, 0, 0)
_SYMLINK_MODE = 0o120000

_HTML = """<div id="workbench-task-sync" aria-hidden="true"></div>"""
_CSS = """:host { display: block; height: 0; overflow: hidden; margin: 0; padding: 0; }"""
_JS_PATH = Path(__file__).with_suffix(".mjs")


def _load_js():
    return _JS_PATH.read_text(encoding="utf8")


def parse_entry_id(entry_id: str) -> tuple[str, str]:
    """Validate and split an entry id into (scope, folder_name)."""
    if not isinstance(entry_id, str):
        raise ValueError("任务条目 ID 类型无效")
    match = _ENTRY_ID_RE.fullmatch(entry_id)
    if not match:
        raise ValueError(f"非法的任务条目 ID：{entry_id!r}")
    scope, folder_name = match.group(1), match.group(2)
    if folder_name in (".", "..") or folder_name.startswith("."):
        raise ValueError(f"非法的任务目录名：{folder_name!r}")
    return scope, folder_name


def scan_workspace_entries(base: Path, trash: Path) -> dict[str, Path]:
    """Return {entry_id: directory_path} for all personal tasks and trashed tasks."""
    entries: dict[str, Path] = {}
    for scope, root_dir in (("active", base), ("trash", trash)):
        if not root_dir.is_dir():
            continue
        for item in sorted(root_dir.iterdir()):
            if item.is_symlink() or not item.is_dir():
                continue
            if item.name.startswith("."):
                continue
            if not (item / "task.md").is_file():
                continue
            eid = f"{scope}/{item.name}"
            if _ENTRY_ID_RE.fullmatch(eid):
                entries[eid] = item
    return entries


def entry_fingerprint(task_dir: Path) -> str:
    """Compute a deterministic SHA-256 content fingerprint of a task directory."""
    digest = hashlib.sha256()
    files: list[tuple[str, Path]] = []
    for root, dirs, names in os.walk(task_dir, followlinks=False):
        dirs.sort()
        names.sort()
        root_path = Path(root)
        for name in names:
            full = root_path / name
            if full.is_symlink() or not full.is_file():
                continue
            rel = full.relative_to(task_dir).as_posix()
            files.append((rel, full))
    files.sort(key=lambda pair: pair[0])
    for rel, full in files:
        data = full.read_bytes()
        digest.update(rel.encode("utf8"))
        digest.update(b"\x00")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\x00")
        digest.update(hashlib.sha256(data).digest())
        digest.update(b"\n")
    return digest.hexdigest()


def pack_task_entry(task_dir: Path, *, max_raw_bytes: int = MAX_SINGLE_ENTRY_RAW_BYTES) -> tuple[str, int, int]:
    """Archive a task folder into a base64 deflated ZIP.

    Returns (zip_b64, compressed_bytes, raw_bytes).
    """
    buf = io.BytesIO()
    raw_total = 0
    file_count = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        files: list[tuple[str, Path]] = []
        for root, dirs, names in os.walk(task_dir, followlinks=False):
            dirs.sort()
            names.sort()
            root_path = Path(root)
            for name in names:
                full = root_path / name
                if full.is_symlink() or not full.is_file():
                    continue
                rel = full.relative_to(task_dir).as_posix()
                files.append((rel, full))
        files.sort(key=lambda pair: pair[0])
        for rel, full in files:
            file_count += 1
            if file_count > MAX_FILES_PER_ENTRY:
                raise ValueError("单个任务文件数超过浏览器缓存上限")
            data = full.read_bytes()
            if len(data) > MAX_SINGLE_FILE_BYTES:
                raise ValueError(f"文件 {rel} 超过单文件 10 MB 上限")
            raw_total += len(data)
            if raw_total > max_raw_bytes:
                raise ValueError("单个任务体积超过浏览器缓存上限")
            info = zipfile.ZipInfo(filename=rel, date_time=_FIXED_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    raw_zip = buf.getvalue()
    return base64.b64encode(raw_zip).decode("ascii"), len(raw_zip), raw_total


def _is_safe_member_name(name: str) -> bool:
    if not name or name.startswith(("/", "\\")) or "\\" in name or ":" in name:
        return False
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return True


def unpack_task_entry(
    entry_id: str,
    zip_b64: str,
    base: Path,
    trash: Path,
    *,
    remaining_budget: int = MAX_BROWSER_STORAGE_BYTES,
) -> tuple[bool, int]:
    """Safely restore a single browser-cached task entry into base or trash.

    Never overwrites an already-existing directory on disk (merge-safe).
    Returns (restored_bool, extracted_raw_bytes).
    """
    scope, folder_name = parse_entry_id(entry_id)
    target_root = base if scope == "active" else trash
    target_root.mkdir(parents=True, exist_ok=True)
    target_dir = safe(target_root, folder_name)
    if target_dir.parent != target_root.resolve():
        raise ValueError("目标恢复目录越界")
    if target_dir.exists():
        return False, 0

    if not isinstance(zip_b64, str) or not zip_b64:
        raise ValueError("快照内容为空")
    try:
        raw_zip = base64.b64decode(zip_b64.encode("ascii"), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("快照 Base64 解码失败") from exc

    staging = target_root / f".restore-{uuid4().hex[:10]}"
    extracted_bytes = 0
    file_count = 0
    has_task_md = False
    try:
        staging.mkdir(parents=True, exist_ok=False)
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == _SYMLINK_MODE:
                    raise ValueError("快照包含非法符号链接")
                if not _is_safe_member_name(info.filename):
                    raise ValueError(f"快照路径非法：{info.filename!r}")
                file_count += 1
                if file_count > MAX_FILES_PER_ENTRY:
                    raise ValueError("快照文件数量超限")
                if info.file_size > MAX_SINGLE_FILE_BYTES:
                    raise ValueError(f"快照单文件超限：{info.filename}")
                data = zf.read(info)
                if len(data) > MAX_SINGLE_FILE_BYTES:
                    raise ValueError(f"快照解压单文件超限：{info.filename}")
                extracted_bytes += len(data)
                if extracted_bytes > min(remaining_budget, MAX_SINGLE_ENTRY_RAW_BYTES):
                    raise ValueError("快照总解压体积超出浏览器缓存配额")
                dst = safe(staging, info.filename)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(data)
                if info.filename == "task.md":
                    has_task_md = True
        if not has_task_md:
            raise ValueError("快照缺少 task.md")
        staging.rename(target_dir)
        return True, extracted_bytes
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _init_sync_state(session_id: str) -> dict:
    state = st.session_state.get("_browser_task_sync")
    if not isinstance(state, dict) or state.get("session") != session_id:
        state = {
            "session": session_id,
            "hydrated": False,
            "hydration_batch_id": None,
            "hydration_ack_chunk": -1,
            "hydration_restored_bytes": 0,
            "hydration_restored_count": 0,
            "last_event_seq": -1,
            "synced_hashes": {},
            "pending_op_id": 0,
            "pending_mutations": [],
            "pending_target_hashes": {},
            "clear_nonce": 0,
            "acked_clear_nonce": 0,
            "total_bytes": 0,
            "entry_count": 0,
            "warning": "",
        }
        st.session_state["_browser_task_sync"] = state
    return state


def request_clear_browser_cache(base: Path, trash: Path, session_id: str) -> None:
    """Delete all personal tasks & trash in the current session and schedule IndexedDB clear."""
    for folder in list(scan_workspace_entries(base, trash).values()):
        shutil.rmtree(folder, ignore_errors=True)
    state = _init_sync_state(session_id)
    state["clear_nonce"] += 1
    state["synced_hashes"] = {}
    state["pending_mutations"] = []
    state["pending_target_hashes"] = {}
    state["total_bytes"] = 0
    state["entry_count"] = 0
    state["warning"] = ""


def get_browser_cache_status(session_id: str) -> dict:
    """Return human-readable summary of browser IndexedDB task sync state."""
    state = _init_sync_state(session_id)
    return {
        "hydrated": bool(state["hydrated"]),
        "entry_count": int(state["entry_count"]),
        "total_bytes": int(state["total_bytes"]),
        "max_bytes": MAX_BROWSER_STORAGE_BYTES,
        "warning": state.get("warning", ""),
    }


def _apply_sync_event(event: dict, state: dict, base: Path, trash: Path) -> None:
    if not isinstance(event, dict):
        return
    if event.get("session") != state["session"]:
        return
    seq = event.get("seq")
    if isinstance(seq, int):
        if seq <= state["last_event_seq"]:
            return
        state["last_event_seq"] = seq

    kind = event.get("kind")
    if kind == "hydrate_chunk":
        batch_id = event.get("batch_id")
        chunk_index = int(event.get("chunk_index", 0))
        chunk_count = max(1, int(event.get("chunk_count", 1)))
        if state["hydration_batch_id"] != batch_id:
            state["hydration_batch_id"] = batch_id
            state["hydration_ack_chunk"] = -1
            state["hydration_restored_bytes"] = 0
            state["hydration_restored_count"] = 0
        if chunk_index <= state["hydration_ack_chunk"]:
            return
        entries = event.get("entries") or []
        skipped_errors = 0
        for row in entries:
            if not isinstance(row, dict):
                continue
            eid = row.get("id", "")
            zip_b64 = row.get("zip_b64", "")
            remaining = MAX_BROWSER_STORAGE_BYTES - state["hydration_restored_bytes"]
            try:
                restored, used = unpack_task_entry(eid, zip_b64, base, trash, remaining_budget=remaining)
            except ValueError:
                skipped_errors += 1
                continue
            if restored:
                state["hydration_restored_bytes"] += used
                state["hydration_restored_count"] += 1
            try:
                scope, fname = parse_entry_id(eid)
                tdir = (base if scope == "active" else trash) / fname
                if tdir.is_dir() and (tdir / "task.md").is_file():
                    state["synced_hashes"][eid] = entry_fingerprint(tdir)
            except ValueError:
                pass
        state["hydration_ack_chunk"] = chunk_index
        state["total_bytes"] = int(event.get("total_bytes") or 0)
        state["entry_count"] = int(event.get("count") or 0)
        if skipped_errors:
            state["warning"] = f"已跳过 {skipped_errors} 条损坏或超限的浏览器缓存条目。"
        if chunk_index + 1 >= chunk_count:
            state["hydrated"] = True

    elif kind == "hydrate_error":
        state["hydrated"] = True
        state["warning"] = "当前浏览器无法访问 IndexedDB（例如受限隐私模式），个人任务仅在本次会话有效。"

    elif kind == "acked":
        op_id = int(event.get("op_id", 0))
        state["total_bytes"] = int(event.get("total_bytes") or state["total_bytes"])
        state["entry_count"] = int(event.get("count") or 0)
        if op_id == state["pending_op_id"]:
            if event.get("ok"):
                state["synced_hashes"] = dict(state["pending_target_hashes"])
                state["pending_mutations"] = []
                state["warning"] = ""
            else:
                state["pending_mutations"] = []
                state["warning"] = str(event.get("error") or "浏览器缓存写入失败，本次任务仍保留在当前会话。")

    elif kind == "cleared":
        nonce = int(event.get("clear_nonce", 0))
        if nonce >= state["acked_clear_nonce"]:
            state["acked_clear_nonce"] = nonce
            state["hydrated"] = True
            state["total_bytes"] = 0
            state["entry_count"] = 0
            state["synced_hashes"] = {}
            state["pending_mutations"] = []
            state["warning"] = ""


def _compute_delta_mutations(state: dict, base: Path, trash: Path) -> None:
    """Compute incremental put/delete mutations once hydration has finished."""
    if not state["hydrated"]:
        return
    if state["clear_nonce"] > state["acked_clear_nonce"]:
        return

    current_dirs = scan_workspace_entries(base, trash)
    current_hashes = {eid: entry_fingerprint(path) for eid, path in current_dirs.items()}
    synced = state["synced_hashes"]

    # If a pending op already represents this exact state, keep waiting for ack.
    if state["pending_mutations"] and state["pending_target_hashes"] == current_hashes:
        return

    mutations: list[dict] = []
    warnings: list[str] = []

    for eid in sorted(set(synced) - set(current_hashes)):
        mutations.append({"op": "delete", "id": eid})

    for eid, fp in sorted(current_hashes.items()):
        if synced.get(eid) == fp:
            continue
        try:
            zip_b64, comp_bytes, raw_bytes = pack_task_entry(current_dirs[eid])
        except ValueError as exc:
            warnings.append(f"{eid}: {exc}")
            continue
        mutations.append({
            "op": "put",
            "id": eid,
            "sha256": fp,
            "zip_b64": zip_b64,
            "size_bytes": comp_bytes,
            "raw_bytes": raw_bytes,
        })

    if warnings:
        state["warning"] = "部分任务超出缓存体积限制未同步：" + "；".join(warnings)

    if mutations:
        state["pending_op_id"] += 1
        state["pending_mutations"] = mutations
        state["pending_target_hashes"] = current_hashes


def _extract_sync_event(obj):
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get("sync_event")
    try:
        return obj["sync_event"]
    except (KeyError, TypeError):
        return getattr(obj, "sync_event", None)


def sync_browser_tasks(base: Path, trash: Path, session_id: str) -> dict:
    """Mount the invisible IndexedDB task-sync V2 component and process hydration/delta sync.

    Must be called near the top of `app.py` (in `public_demo` mode) BEFORE
    `personal_items` / `trash_items` are scanned, so hydrated tasks appear
    immediately on page reload.
    """
    state = _init_sync_state(session_id)

    # Read any incoming component event stored by Streamlit prior to re-rendering
    prev_evt = _extract_sync_event(st.session_state.get("visitor_task_sync"))
    if isinstance(prev_evt, dict):
        _apply_sync_event(prev_evt, state, base, trash)

    # After applying any hydration or ack, compute incremental mutations if needed
    _compute_delta_mutations(state, base, trash)

    if state["clear_nonce"] > state["acked_clear_nonce"]:
        mode = "clear"
    elif not state["hydrated"]:
        mode = "hydrate"
    else:
        mode = "sync"

    payload = {
        "session": session_id,
        "mode": mode,
        "ack_chunk": state["hydration_ack_chunk"],
        "batch_id": state["hydration_batch_id"] or "",
        "op_id": state["pending_op_id"],
        "mutations": state["pending_mutations"] if mode == "sync" else [],
        "clear_nonce": state["clear_nonce"],
        "max_bytes": MAX_BROWSER_STORAGE_BYTES,
    }

    component = st.components.v2.component(
        "workbench_visitor_tasks",
        html=_HTML,
        css=_CSS,
        js=_load_js(),
    )
    result = component(
        key="visitor_task_sync",
        data=payload,
        default={"sync_event": None},
        on_sync_event_change=lambda: None,
    )
    # Process immediately if Streamlit returned a fresh event on this call
    evt = _extract_sync_event(result)
    if isinstance(evt, dict):
        _apply_sync_event(evt, state, base, trash)
        _compute_delta_mutations(state, base, trash)

    return get_browser_cache_status(session_id)
