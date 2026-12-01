from agent.registry import Registry


def test_comparison_read_only(tmp_path):
    r = Registry(tmp_path,tmp_path)
    result = r.execute("compare_start_methods",{})
    assert "六端" in result["star_delta"] and r.design is None and r.status is None
