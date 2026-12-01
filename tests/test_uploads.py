import pytest
from tools.files import save_upload,read_material


def test_upload_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("MOTOR_TASK_BYTES","6")
    save_upload(tmp_path,"a.md",b"123")
    save_upload(tmp_path,"a.md",b"456")
    assert {f.read_bytes() for f in (tmp_path/"materials").iterdir()} == {b"123",b"456"}
    with pytest.raises(ValueError,match="总量"):
        save_upload(tmp_path,"b.md",b"x")


@pytest.mark.parametrize("name", ["../test.txt","CON.md","x?.txt","dir/a.md","a.exe"])
def test_invalid_upload(tmp_path,name):
    with pytest.raises(ValueError):
        save_upload(tmp_path,name,b"input")


def test_bad_pdf(tmp_path):
    save_upload(tmp_path,"a.pdf",b"invalid fixture")
    with pytest.raises(ValueError,match="PDF"):
        read_material(tmp_path,"materials/a.pdf")
