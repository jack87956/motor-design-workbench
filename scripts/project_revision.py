"""离线工程修订工具。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.project_audit import inspect
from tools.project_change import revise


def main():
    parser = argparse.ArgumentParser(description="校核、提取或修订 Stage 2 工程模型")
    actions = parser.add_subparsers(dest="action",required=True)
    for name in ("verify","extract","revise"):
        command = actions.add_parser(name)
        command.add_argument("version",type=Path)
        if name!="verify":
            command.add_argument("engineering_json",type=Path)
        if name=="revise":
            command.add_argument("new_version",type=Path)
    args = parser.parse_args()
    if args.action=="revise":
        result = revise(args.version,args.engineering_json,args.new_version)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return
    errors = inspect(args.version)
    if errors:
        raise ValueError("；".join(errors))
    if args.action=="extract":
        model = json.loads((args.version/"design_model.json").read_text(encoding="utf8"))
        with args.engineering_json.open("x",encoding="utf8") as f:
            json.dump(model["engineering"],f,ensure_ascii=False,indent=2)
    print("工程模型与本版成果结构一致")


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError) as exc:
        sys.exit(str(exc))
