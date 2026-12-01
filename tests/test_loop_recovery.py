import time
from test_design import Script
from agent.loop import run_agent


def test_time_budget(tmp_path):
    (tmp_path/"task.md").write_text("任务",encoding="utf8")
    class Slow(Script):
        def chat(self, messages):
            time.sleep(.5)
            raise RuntimeError("late")
    _, meta = run_agent(tmp_path,mock=Slow([]),max_seconds=.1)
    assert meta["status"] == "timeout"


def test_internal(tmp_path,monkeypatch):
    from agent.registry import Registry
    (tmp_path/"task.md").write_text("任务", encoding="utf8")
    def broken(*args):
        raise RuntimeError("PRIVATE-detail")
    monkeypatch.setattr(Registry,"execute",broken)
    folder, meta = run_agent(tmp_path,mock=Script([("list_files",{})]))
    assert meta["status"] == "internal_error"
    assert "PRIVATE-detail" not in (folder/"error.txt").read_text()
