import json
from test_design import Script,params
from agent.loop import run_agent
from tools.design import build,validate_design


def test_revision_links(tmp_path):
    ids = []
    for amps in [15.2,16]:
        (tmp_path/"task.md").write_text(f"正反转 7.5 kW 380 V {amps} A",encoding="utf8")
        folder, meta = run_agent(tmp_path,mock=Script([("prepare_design",dict(params(),current_a=amps)),
                           ("validate_design",{}),("export_design_files",{"note":"工程初稿"})]))
        model = json.loads((folder/"design_model.json").read_text(encoding="utf8"))
        assert meta["model_revision"] == model["revision"]
        assert model["parent_revision"] == (ids[-1] if ids else None)
        ids.append(model["revision"])
    assert ids[0] != ids[1]


def test_mutated_description():
    d = build(params())
    d["ir"]["transitions"][0]["requires"].append("ZS")
    assert not validate_design(d)["passed"]
