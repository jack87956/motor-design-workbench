from copy import deepcopy
import pytest

from test_design import params
from tools.design import build, validate_design
from tools.ir import simulate


@pytest.mark.parametrize("defect", ["interlock", "priority", "standstill", "unreachable"])
def test_counterexample(defect):
    ir = deepcopy(build(params())["ir"])
    first = ir["transitions"][0]
    if defect == "interlock":
        first["inhibit"] = []
    elif defect == "priority":
        ir["reset_priority"] = "after_start"
    elif defect == "standstill":
        first["requires"].remove("ZS")
    else:
        ir["transitions"].clear()
    result = simulate(ir, "reverse")
    assert result["status"] == "fail" and result["trace"]
    assert result["trace"][-1]["actual"] != result["trace"][-1]["expected"]


def test_mapping_and_pending():
    d = build(params())
    d["ir"]["io"][0]["地址"] = "X33"
    assert not validate_design(d)["passed"]
    d = build(params("star_delta"))
    assert not validate_design(d)["stages"]["simulated"]


def test_deterministic_sequences():
    import random
    from tools.ir import scan, reference
    rng = random.Random(742)
    ir = build(params())["ir"]
    actual = expected = prev = frozenset()
    for _ in range(250):
        now = frozenset(k for k in ["POWER","SB0","FR","SB1","SB2","ZS"] if rng.getrandbits(1))
        actual = scan(ir,actual,prev,now)
        expected = reference("reverse",expected,prev,now)
        assert actual == expected
        prev = now
