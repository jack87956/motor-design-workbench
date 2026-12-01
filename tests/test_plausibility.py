import pytest
from test_design import params
from tools.design import build, validate_design


@pytest.mark.parametrize("amps", [2, 10])
def test_impossible(amps):
    with pytest.raises(ValueError, match="核实铭牌"):
        build(dict(params(), current_a=amps))


@pytest.mark.parametrize("amps,warning", [(15.2, False), (30, True)])
def test_advisory(amps, warning):
    plate = validate_design(build(dict(params(), current_a=amps)))["nameplate"]
    assert bool(plate["warning"]) == warning


@pytest.mark.parametrize("field", ["efficiency","cos_phi"])
@pytest.mark.parametrize("invalid", [0,-1,1.01,float("nan")])
def test_invalid_estimate(field, invalid):
    p = dict(params(), current_a=None, efficiency=.85, cos_phi=.85)
    p[field] = invalid
    with pytest.raises(ValueError):
        build(p)


def test_calculated():
    p = dict(params(), current_a=None, efficiency=.85, cos_phi=.85)
    assert build(p)["nameplate"]["source_type"] == "calculated"
