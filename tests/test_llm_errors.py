import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from agent.loop import run_agent


@pytest.mark.parametrize("code,count", [(401, 1), (402, 1), (429, 4), (503, 4)])
def test_server_errors(tmp_path, monkeypatch, code, count):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            calls.append(1)
            self.send_response(code)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"test"}}')

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
        monkeypatch.setattr("agent.llm.time.sleep", lambda _: None)
        (tmp_path / "task.md").write_text("验证", encoding="utf8")
        folder, meta = run_agent(tmp_path, key="test-only", model="test")
        assert meta["status"] == "llm_error" and str(code) in meta["message"]
        assert len(calls) == count and "llm_error" in (folder / "trace.jsonl").read_text(encoding="utf8")
    finally:
        server.shutdown()
        server.server_close()
