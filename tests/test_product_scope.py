from tools.intent import interpret


def test_multiple_motors():
    assert interpret("两台电机分别直接启动")["template"] == "unsupported"
