"""按当前 Windows 用户保存本工作台的 DeepSeek 凭据。"""
import os

TARGET = "MotorDesignWorkbench/DeepSeek"


def load_key():
    if os.name != "nt":
        return None
    from win32ctypes.pywin32 import win32cred, pywintypes

    try:
        record = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error as error:
        if error.winerror == 1168:  # ERROR_NOT_FOUND
            return None
        raise
    # pywin32-ctypes 将字符串写为 Windows 宽字符，返回的 blob 不含终止符。
    return record["CredentialBlob"].decode("utf-16-le")


def save_key(key):
    from win32ctypes.pywin32 import win32cred

    if not key.strip():
        raise ValueError("请先输入密钥")
    win32cred.CredWrite(dict(
        Type=win32cred.CRED_TYPE_GENERIC, TargetName=TARGET, UserName="DeepSeek",
        CredentialBlob=key.strip(), Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE,
    ))
