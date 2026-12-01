from tools.version import fingerprint


def test_dirty_change(tmp_path):
    (tmp_path/"agent").mkdir()
    file = tmp_path/"agent"/"example.py"
    file.write_text("original")
    before = fingerprint(tmp_path)
    file.write_text("changed")
    assert fingerprint(tmp_path) != before
