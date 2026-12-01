import argparse
import os
from pathlib import Path
from agent.mock import ExampleMock
from agent.loop import run_agent

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="执行电机控制设计任务")
    parser.add_argument("task_dir")
    args = parser.parse_args()
    mock = ExampleMock(Path(args.task_dir).resolve()) if os.getenv("LLM_MODE") == "mock" else None
    folder, meta = run_agent(args.task_dir, mock=mock)
    print(meta["status"], meta["message"], folder)
    raise SystemExit(0 if meta["status"] in ("complete", "needs_input", "refused", "unsupported") else 1)
