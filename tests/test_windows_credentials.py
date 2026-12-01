import os
from uuid import uuid4

import pytest
from agent import credentials


@pytest.mark.skipif(os.name != "nt", reason="使用真实 Windows 凭据管理器")
def test_windows_key_round_trip(monkeypatch):
    from win32ctypes.pywin32 import win32cred

    target = "MotorDesignWorkbench/Test/" + uuid4().hex
    monkeypatch.setattr(credentials, "TARGET", target)
    credentials.save_key("sk-test-first")
    try:
        assert credentials.load_key() == "sk-test-first"
        credentials.save_key(" sk-test-replacement ")
        assert credentials.load_key() == "sk-test-replacement"
    finally:
        win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC)
