from tools.evidence import frequencies


def test_frequency_context():
    info = frequencies({"task.md":"供电频率 50 Hz；变频器输出 30 Hz；铭牌额定频率 60 Hz"})
    assert info["status"] == "pending"
    assert {r["kind"] for r in info["evidence"]} == {"supply","nameplate","other"}
    assert frequencies({"task.md":"供电频率 50 Hz，铭牌频率 50 Hz"})["status"] == "pass"
