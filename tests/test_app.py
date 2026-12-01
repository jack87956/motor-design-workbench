from pathlib import Path
from streamlit.testing.v1 import AppTest
from tools.design import ROOT
from agent.mock import ExampleMock
from agent.loop import run_agent


def test_save_credential_in_one_click(monkeypatch, tmp_path):
    import os
    import pytest
    if os.name != "nt":
        pytest.skip("Windows 凭据管理器界面")
    monkeypatch.setattr("tools.design.ROOT", tmp_path)
    stored = {}
    monkeypatch.setattr("agent.credentials.load_key", lambda: stored.get("key"))
    monkeypatch.setattr("agent.credentials.save_key", lambda value: stored.update(key=value))
    app = AppTest.from_file(str(ROOT / "app.py")).run()
    next(field for field in app.text_input if field.label == "DeepSeek API Key").input("test-only")
    next(button for button in app.button if button.label == "保存到此电脑").click().run()
    assert stored == {"key": "test-only"}
    assert any("保存成功" in item.value for item in app.success)
    reopened = AppTest.from_file(str(ROOT / "app.py")).run()
    assert any("本机已保存" in item.value for item in reopened.success)


def test_web_create_reopen_preview(tmp_path, monkeypatch):
    import tools.design

    monkeypatch.setattr(tools.design, "ROOT", tmp_path)
    (tmp_path / "examples").mkdir()
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    next(field for field in at.text_input if field.label == "任务名称").input('输送机 <FX2N> & "急停"')
    at.text_area[0].input("正反转")
    next(b for b in at.button if b.label == "保存任务").click().run()
    assert not at.exception
    assert any(
        '<div class="chat-topbar-title">输送机 &lt;FX2N&gt; &amp; &quot;急停&quot;</div>' in item.value
        for item in at.markdown
    )
    task = next((tmp_path / "tasks").iterdir())
    assert "正反转" in (task / "task.md").read_text(encoding="utf8")
    # 用独立临时夹具生成已知成果，验证离线预览；不写入项目实例目录。
    client = ExampleMock(ROOT / "examples/task_01_reverse")
    import shutil

    shutil.copytree(ROOT / "examples/task_01_reverse/materials", task / "materials", dirs_exist_ok=True)
    folder, meta = run_agent(task, mock=client)
    assert meta["status"] == "complete"
    display = task / "output" / folder.name
    display.parent.mkdir()
    shutil.copytree(folder, display)
    at.run()
    assert not at.exception
    assert at.get("download_button")
    next(b for b in at.button if b.label == "删除所选任务").click().run()
    assert not at.exception and not task.exists()
    assert (tmp_path / "tasks/.trash" / task.name / "task.md").exists()
    at.button(key="trash_batch_all").click().run()
    next(b for b in at.button if b.label == "恢复所选任务").click().run()
    assert not at.exception and display.exists() and at.get("download_button")


def test_batch_task_removal(tmp_path, monkeypatch):
    import tools.design
    monkeypatch.setattr(tools.design, "ROOT", tmp_path)
    for group, name in [("tasks","a"),("tasks","b"),("tasks","c"),("examples","demo")]:
        folder = tmp_path / group / name
        folder.mkdir(parents=True)
        (folder / "task.md").write_text("# " + name, encoding="utf8")
    app = AppTest.from_file(str(ROOT / "app.py")).run()
    def click(label):
        next(b for b in app.button if b.label == label).click().run()
        assert not app.exception
    app.button(key="personal_batch_all").click().run()
    assert len(app.multiselect(key="personal_batch").value) == 3
    click("移入回收站")
    app.button(key="trash_batch_all").click().run()
    click("永久删除所选任务")
    click("取消删除")
    assert len(list((tmp_path / "tasks/.trash").iterdir())) == 3
    app.button(key="trash_batch_none").click().run()
    app.multiselect(key="trash_batch").set_value([str(Path("tasks/.trash") / n) for n in ("a","b")]).run()
    click("永久删除所选任务")
    click("确认永久删除 2 项")
    assert [p.name for p in (tmp_path / "tasks/.trash").iterdir()] == ["c"]
    assert (tmp_path / "examples/demo/task.md").exists()


def test_sidebar_project_version_tree_delete_and_chat_input(tmp_path, monkeypatch):
    import json
    import tools.design

    monkeypatch.setattr(tools.design, "ROOT", tmp_path)
    ex_dir = tmp_path / "examples" / "demo_case"
    (ex_dir / "materials").mkdir(parents=True)
    (ex_dir / "task.md").write_text("# 示例双泵控制\n\n示例需求说明。", encoding="utf8")

    proj_dir = tmp_path / "tasks" / "proj-a1b2c3"
    (proj_dir / "materials").mkdir(parents=True)
    (proj_dir / "task.md").write_text("# 个人正反转项目\n\n初始设计需求。\n\n用户补充：增加急停自锁。", encoding="utf8")
    for ver_name, msg in [
        ("2026-11-30_10-00-00-v1", "初版草稿待补充"),
        ("2026-11-30_11-30-00-v2", "二版更新待补充"),
    ]:
        vdir = proj_dir / "output" / ver_name
        vdir.mkdir(parents=True)
        (vdir / "run_meta.json").write_text(
            json.dumps({"status": "needs_input", "message": msg}, ensure_ascii=False),
            encoding="utf8",
        )
        (vdir / "trace.jsonl").write_text('{"event": "ok"}\n', encoding="utf8")

    rel_proj = str(proj_dir.relative_to(tmp_path))
    rel_ex = str(ex_dir.relative_to(tmp_path))

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    assert not at.exception
    # 新建对话页底部存在对话框，左侧存在“＋ 新建对话”按钮、展开/收起三角及右侧删除按钮
    assert len(at.chat_input) == 1
    assert at.button(key="nav_new_chat")
    assert at.button(key="tgl_sec_personal").label.startswith("▾ 我的项目")
    assert at.button(key="tgl_sec_examples").label.startswith("▾ 内置示例")
    assert at.button(key=f"tgl_proj_{rel_proj}").label == "▾"
    assert at.button(key=f"del_proj_{rel_proj}")
    assert at.button(key=f"del_ver_{rel_proj}_2026-11-30_10-00-00-v1")
    assert at.button(key=f"del_ver_{rel_proj}_2026-11-30_11-30-00-v2")
    assert at.button(key=f"lock_proj_{rel_ex}").disabled

    # 点击项目左侧 ▾ 收起其版本树 -> 图标切换为 ▸ 且隐藏版本按钮，再点一次恢复 ▾
    at.button(key=f"tgl_proj_{rel_proj}").click().run()
    assert not at.exception
    assert at.button(key=f"tgl_proj_{rel_proj}").label == "▸"
    assert not any(b.key == f"ver_{rel_proj}_2026-11-30_10-00-00-v1" for b in at.button)
    at.button(key=f"tgl_proj_{rel_proj}").click().run()
    assert not at.exception
    assert at.button(key=f"tgl_proj_{rel_proj}").label == "▾"
    assert any(b.key == f"ver_{rel_proj}_2026-11-30_10-00-00-v1" for b in at.button)

    # 点击分区标题 ▾ 收起“我的项目”分区 -> 图标切换为 ▸ 且隐藏项目，再点一次恢复 ▾
    at.button(key="tgl_sec_personal").click().run()
    assert not at.exception
    assert at.button(key="tgl_sec_personal").label.startswith("▸ 我的项目")
    assert not any(b.key == f"proj_{rel_proj}" for b in at.button)
    at.button(key="tgl_sec_personal").click().run()
    assert not at.exception
    assert at.button(key="tgl_sec_personal").label.startswith("▾ 我的项目")
    assert any(b.key == f"proj_{rel_proj}" for b in at.button)

    # 点击侧边栏 v1 版本直接打开项目并切换到 v1
    at.button(key=f"ver_{rel_proj}_2026-11-30_10-00-00-v1").click().run()
    assert not at.exception
    assert at.session_state["task"] == rel_proj
    assert any("初版草稿待补充" in item.value for item in at.info)
    assert len(at.chat_input) == 1

    # 点击侧边栏 v1 右侧删除按钮 -> 移入 .trash_versions，保留项目与 v2
    at.button(key=f"del_ver_{rel_proj}_2026-11-30_10-00-00-v1").click().run()
    assert not at.exception
    assert not (proj_dir / "output" / "2026-11-30_10-00-00-v1").exists()
    assert (proj_dir / ".trash_versions" / "2026-11-30_10-00-00-v1" / "run_meta.json").is_file()
    assert (proj_dir / "output" / "2026-11-30_11-30-00-v2" / "run_meta.json").is_file()
    assert any("二版更新待补充" in item.value for item in at.info)

    # 在底部对话框恢复已删版本 v1
    at.button(key=f"restore_ver_{rel_proj}_2026-11-30_10-00-00-v1").click().run()
    assert not at.exception
    assert (proj_dir / "output" / "2026-11-30_10-00-00-v1" / "run_meta.json").is_file()

    # 点击左上角“＋ 新建对话”返回新建对话页
    at.button(key="nav_new_chat").click().run()
    assert not at.exception
    assert at.session_state["task"] == "新建任务"

    # 点击侧边栏项目右侧删除按钮 -> 移入 tasks/.trash，内置示例不受影响
    at.button(key=f"del_proj_{rel_proj}").click().run()
    assert not at.exception
    assert not proj_dir.exists()
    assert (tmp_path / "tasks/.trash" / proj_dir.name / "task.md").is_file()
    assert (ex_dir / "task.md").is_file()


def test_chat_input_creates_project_and_continues_conversation(tmp_path, monkeypatch):
    import json
    import tools.design

    monkeypatch.setattr(tools.design, "ROOT", tmp_path)
    (tmp_path / "examples").mkdir()
    calls = []

    def fake_run_agent(task_dir, **kwargs):
        calls.append(task_dir)
        out = task_dir / "output" / f"2026-11-30_12-00-0{len(calls)}-stub"
        out.mkdir(parents=True)
        meta = {"status": "needs_input", "message": f"第{len(calls)}轮模拟回复"}
        (out / "run_meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf8")
        (out / "trace.jsonl").write_text('{"step": 1}\n', encoding="utf8")
        return out, meta

    monkeypatch.setattr("agent.loop.run_agent", fake_run_agent)

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    assert not at.exception
    at.chat_input[0].set_value("设计一台 7.5kW 电机正反转带急停保护").run()
    assert not at.exception
    assert len(calls) == 1
    created_rel = at.session_state["task"]
    assert created_rel != "新建任务"
    created_dir = tmp_path / created_rel
    assert "7.5kW" in (created_dir / "task.md").read_text(encoding="utf8")
    assert any("第1轮模拟回复" in item.value for item in at.info)

    # 继续在右侧底部对话框追问 -> 追加用户补充并生成 v2
    at.chat_input[0].set_value("增加零速停稳反馈 ZS").run()
    assert not at.exception
    assert len(calls) == 2
    assert "用户补充：增加零速停稳反馈 ZS" in (created_dir / "task.md").read_text(encoding="utf8")
    assert any("第2轮模拟回复" in item.value for item in at.info)
