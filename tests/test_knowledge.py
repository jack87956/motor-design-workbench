from tools.knowledge import retrieve


def test_sources():
    assert retrieve("咖啡") == []
    hits = retrieve("过载保护")
    assert any(h["章节"] == "短路与过载" and "第1、10张" in h["页码"] for h in hits)
