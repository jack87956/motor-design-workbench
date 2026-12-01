import json
import shutil
from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from agent import llm, loop
from tools import deepseek_spec_proposer
from tools.design import ROOT


MISSING_KEY_PROMPT = (
    "请先在左下角『⚙️ 模型与 API 设置』输入你的 DeepSeek API Key"
    "（工作台仅在当前会话使用）；不填 Key 也可直接浏览左侧全部 11 个内置示例并操作数字孪生仿真台"
)
PUMP = "task_09_alternating_dual_pump"
DRAFT_EXAMPLE = "task_06_dual_pump_standby"


@pytest.fixture
def public_workspace(tmp_path, monkeypatch):
    import tools.design

    monkeypatch.setattr(tools.design, "ROOT", tmp_path)
    monkeypatch.setattr("agent.credentials.load_key", lambda: None)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    marker = tmp_path / ".streamlit" / "public-demo"
    marker.parent.mkdir()
    marker.touch()
    return tmp_path


def _open_app():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not app.exception
    return app


def _button(app, label):
    return next(button for button in app.button if button.label == label)


def _save(app, title):
    next(field for field in app.text_input if field.label == "任务名称").input(title)
    next(field for field in app.text_area if field.label == "设计要求").input("输送机课程示例")
    _button(app, "保存任务").click().run()
    assert not app.exception
    return Path(app.session_state["task"])


def _open_example(app, name):
    rel = str(Path("examples") / name)
    app.selectbox(key="task").set_value(rel).run()
    assert not app.exception and not app.error
    return rel


def _assert_missing_key(app):
    assert not app.exception
    assert any(message.value == MISSING_KEY_PROMPT for message in app.warning)


def _unexpected_generation(*args, **kwargs):
    raise AssertionError("缺少密钥的访客操作不应调用模型")


def test_public_generation_without_key_keeps_tasks_unchanged(public_workspace, monkeypatch):
    monkeypatch.setattr(loop, "run_agent", _unexpected_generation)
    monkeypatch.setenv("LLM_API_KEY", "server-shared-fixture")
    app = _open_app()
    assert app.session_state["visitor_api_key"]["api_key"] == ""
    assert not any(button.label == "保存到此电脑" for button in app.sidebar.button)

    next(field for field in app.text_area if field.label == "设计要求").input("模拟新建设计")
    _button(app, "保存并立即生成").click().run()
    _assert_missing_key(app)
    assert not list((public_workspace / "tasks").rglob("task.md"))

    rel = _save(app, "缺 Key 验收用任务")
    task = public_workspace / rel
    original = (task / "task.md").read_bytes()
    _button(app, "🚀 立即生成本版初稿").click().run()
    _assert_missing_key(app)

    app.chat_input[0].set_value("模拟继续生成").run()
    _assert_missing_key(app)
    assert not (task / "output").exists()
    assert (task / "task.md").read_bytes() == original


def test_public_request_uses_session_key_without_persisting_it(public_workspace, monkeypatch):
    fixture_key = "request-only-visitor-fixture"
    api_requests = []
    original_client = llm.OpenAI
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:19/v1")

    def response(request):
        assert request.headers["Authorization"] == f"Bearer {fixture_key}"
        assert fixture_key.encode() not in request.content
        api_requests.append(request.url.path)
        if len(api_requests) == 1:
            return httpx.Response(200, json={
                "id": "fixture",
                "object": "chat.completion",
                "created": 1,
                "model": "fixture",
                "choices": [{
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "本地模拟回复"},
                }],
            })
        return httpx.Response(401, json={"error": {"message": fixture_key}})

    with httpx.Client(transport=httpx.MockTransport(response), trust_env=False) as client:
        monkeypatch.setattr(llm, "OpenAI", lambda **options: original_client(http_client=client, **options))
        first = _open_app()
        first.session_state["visitor_api_key"]["api_key"] = fixture_key
        next(field for field in first.text_area if field.label == "设计要求").input("模拟验收用任务")
        _button(first, "保存并立即生成").click().run()
        assert not first.exception

    assert api_requests == ["/v1/chat/completions"] * 2
    versions = list((public_workspace / first.session_state["task"] / "output").iterdir())
    assert len(versions) == 1
    version = versions[0]
    assert json.loads((version / "run_meta.json").read_text(encoding="utf8"))["status"] == "llm_error"
    assert (version / "trace.jsonl").is_file() and (version / "checkpoint.json").is_file()
    assert all(fixture_key.encode() not in path.read_bytes()
               for path in public_workspace.rglob("*") if path.is_file())
    assert _open_app().session_state["visitor_api_key"]["api_key"] == ""


def test_public_defect_demo_without_key(public_workspace, monkeypatch):
    monkeypatch.setattr(deepseek_spec_proposer, "DeepSeekSpecProposer", _unexpected_generation)
    shutil.copytree(ROOT / "examples" / PUMP, public_workspace / "examples" / PUMP)
    app = _open_app()
    _open_example(app, PUMP)
    assert any("交互式数字孪生仿真台" in tab.label for tab in app.tabs)
    _button(app, "一键运行：注入缺陷并由 DeepSeek 反例修复").click().run()
    _assert_missing_key(app)


def test_public_sessions_own_their_tasks_and_trash(public_workspace):
    shutil.copytree(ROOT / "examples" / PUMP, public_workspace / "examples" / PUMP)
    first, second = _open_app(), _open_app()
    first_task = _save(first, "访客甲专属")
    second_task = _save(second, "访客乙专属")
    assert first_task.parent != second_task.parent
    for session, own, other in (
        (first, first_task, second_task),
        (second, second_task, first_task),
    ):
        session.run()
        assert session.button(key=f"proj_{own}")
        assert not any(button.key == f"proj_{other}" for button in session.button)
        assert session.button(key=f"lock_proj_{Path('examples') / PUMP}").disabled

    second.session_state["next_task"] = str(first_task)
    second.run()
    assert second.session_state["task"] == "新建任务"
    _button(first, "删除所选任务").click().run()
    second.run()
    assert (public_workspace / first_task.parent / ".trash" / first_task.name / "task.md").is_file()
    assert first.button(key="trash_batch_all")
    assert not any(button.key == "trash_batch_all" for button in second.button)
    assert (public_workspace / second_task / "task.md").is_file()


def test_public_example_draft_is_read_only(public_workspace):
    example = public_workspace / "examples" / DRAFT_EXAMPLE
    shutil.copytree(ROOT / "examples" / DRAFT_EXAMPLE, example)
    (example / "materials" / "frozen_pack.json").unlink()
    draft = next((example / "output").glob("*/draft_property_pack.json"))
    original = draft.read_bytes()

    app = _open_app()
    rel = _open_example(app, DRAFT_EXAMPLE)
    app.button(key=f"ver_{rel}_{draft.parent.name}").click().run()
    assert not app.exception
    assert any("等待人工审核冻结" in message.value for message in app.warning)
    assert not any(button.key == f"freeze_btn_{draft.parent.name}" for button in app.button)
    assert draft.read_bytes() == original
