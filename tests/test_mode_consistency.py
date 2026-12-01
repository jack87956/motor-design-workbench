import pytest
from tools.intent import interpret


@pytest.mark.parametrize("request_text,mode", [
    ("不需要正反转，直接启动", "direct"),
    ("不允许正反转同时吸合", "reverse"),
    ("不采用点动或反接制动，单向直接启动", "direct"),
    ("直接启动的正反转", "reverse"),
    ("正反转并采用星三角启动", "unsupported"),
    ("请设计电机控制", "ambiguous"),
    ("双泵交替运行，直接启动", "unsupported"),
    ("不采用星三角启动，直接启动", "direct"),
])
def test_intent(request_text, mode):
    assert interpret(request_text)["template"] == mode
