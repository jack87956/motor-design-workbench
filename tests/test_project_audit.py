import pytest
from test_design import params
from tools.design import build,validate_design
from tools.files import export
from tools.project_audit import inspect


@pytest.mark.parametrize("name,old,new",[
    ("main_circuit.svg",'data-net="feed.L1"','data-net="feed.L2"'),
    ("control_circuit.svg","stop.in</text>","虚假端号</text>"),
    ("wiring.csv","control.feed","control.return"),
    ("bom.csv","LC1D18","错误型号"),
    ("io_table.csv","X0","Y0")
])
def test_independent_artifact_checks(tmp_path,name,old,new):
    d=build(params())
    export(tmp_path,d,validate_design(d),"测试")
    assert inspect(tmp_path)==[]
    p=tmp_path/name
    s=p.read_text(encoding="utf8")
    assert old in s
    p.write_text(s.replace(old,new),encoding="utf8")
    assert inspect(tmp_path,verify_manifest=False)


def test_old_validation_invalidated(tmp_path):
    d=build(params())
    v=validate_design(d)
    d["engineering"]["terminals"][0]["label"]="功能端-改"
    with pytest.raises(ValueError):
        export(tmp_path,d,v,"")
    assert not list(tmp_path.iterdir())
