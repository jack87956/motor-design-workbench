"""使用本地 HTTP 服务穿过真实 SDK，校核工具回填协议。"""

import json
import threading
import pytest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4
from agent.loop import run_agent


@pytest.mark.parametrize("interrupt", [False, True])
def test_sdk_round_trip(tmp_path, monkeypatch, interrupt):
    root = tmp_path / "case"
    (root / "materials").mkdir(parents=True)
    (root / "task.md").write_text("请设计直接启动", encoding="utf8")
    (root / "materials" / "plate.md").write_text("7.5kW 380V 15.2A", encoding="utf8")
    args = dict(
        mode="direct",
        plc="FX2N",
        power_kw=7.5,
        voltage_v=380,
        current_a=15.2,
        efficiency=None,
        cos_phi=None,
        six_terminals=False,
        delta_voltage_v=None,
        reduced_start_ok=False,
        source="plate.md",
    )
    steps = iter(
        [
            ("list_files", {}),
            ("read_file", {"path": "materials/plate.md", "offset": 0}),
            ("prepare_design", args),
            ("validate_design", {}),
            ("export_design_files", {"note": "测试说明"}),
        ]
    )
    requests = []
    interrupted = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if interrupt and len(requests) == 3 and len(interrupted) < 4:
                interrupted.append(1)
                self.send_response(503)
                self.end_headers()
                return
            requests.append(data)
            name, args = next(steps)
            call = {
                "id": uuid4().hex,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
            message = {"role": "assistant", "content": None, "tool_calls": [call]}
            body = json.dumps(
                dict(
                    id="local-test",
                    object="chat.completion",
                    created=0,
                    model="fixture",
                    choices=[dict(index=0, message=message, finish_reason="tool_calls")],
                )
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setattr("agent.llm.time.sleep", lambda _: None)
        folder, m = run_agent(root, key="local-test", model="fixture")
        if interrupt:
            assert m["status"] == "llm_error" and (folder / "checkpoint.json").exists()
            folder, m = run_agent(root, key="local-test", model="fixture")
            assert "resumed_from" in (folder / "trace.jsonl").read_text(encoding="utf8")
        assert m["status"] == "complete", m
        assert {p.name for p in folder.iterdir()} >= {
            "design_report.md",
            "validation.json",
            "main_circuit.svg",
            "control_circuit.svg",
            "bom.csv",
            "io_table.csv",
            "trace.jsonl",
            "run_meta.json",
        }
        for request in requests[1:]:
            before, reply = request["messages"][-2:]
            assert before["tool_calls"][0]["id"] == reply["tool_call_id"]
    finally:
        server.shutdown()
        server.server_close()
