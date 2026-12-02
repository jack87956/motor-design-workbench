import copy
import json
import os
import time
from openai import OpenAI, APIConnectionError, APIStatusError
from agent.registry import schemas
from agent.credentials import load_key
from tools.design import ROOT


DEFAULTS = json.loads((ROOT / "data/deepseek.json").read_text(encoding="utf8"))


def setting(name):
    value = os.environ.get(name)
    if value or os.name != "nt":
        return value
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


class LLMError(RuntimeError):
    pass


class DeepSeek:
    def __init__(self, key=None, model=None, *, thinking=None, request_timeout=None):
        self.model = model or setting("LLM_MODEL") or DEFAULTS["model"]
        base_url = setting("LLM_BASE_URL") or DEFAULTS["base_url"]
        is_deepseek_default = base_url.rstrip("/") == DEFAULTS["base_url"]
        key = key or setting("LLM_API_KEY") or setting("DEEPSEEK_API_KEY")
        if not key and is_deepseek_default:
            key = load_key()
        if not key:
            raise ValueError("请在侧栏输入 DeepSeek API Key 或配置 LLM_API_KEY")
        configured = setting("LLM_EXTRA_BODY")
        self.extra_body = copy.deepcopy(
            json.loads(configured) if configured else (DEFAULTS["extra_body"] if is_deepseek_default else {})
        )
        if not isinstance(self.extra_body, dict):
            raise ValueError("LLM_EXTRA_BODY 需为 JSON 对象")
        self.thinking = bool(thinking) if thinking is not None else (
            isinstance(self.extra_body.get("thinking"), dict)
            and self.extra_body["thinking"].get("type") == "enabled"
        )
        if thinking is True:
            self.extra_body["thinking"] = {"type": "enabled"}
        elif thinking is False and (is_deepseek_default or "thinking" in self.extra_body):
            self.extra_body["thinking"] = {"type": "disabled"}
        self.request_timeout = float(request_timeout) if request_timeout is not None else 90.0
        self.client = OpenAI(
            api_key=key,
            base_url=base_url,
            timeout=self.request_timeout,
            max_retries=0,
        )

    def chat(self, messages, deadline=None):
        for attempt in range(4):
            remaining = self.request_timeout if deadline is None else deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("达到请求时间预算")
            try:
                answer = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    timeout=min(self.request_timeout, remaining),
                    tools=schemas(),
                    extra_body=self.extra_body,
                )
                return answer.choices[0].message
            except (APIConnectionError, APIStatusError) as exc:
                code = getattr(exc, "status_code", 0)
                errors = {400:"请求字段或接口配置无效",422:"服务端无法处理请求参数",401: "密钥认证失败", 402: "账号余额不足", 429: "请求限流", 0: "网络连接失败或超时"}
                if attempt == 3 or code not in (0, 408, 429, 500, 502, 503, 504):
                    raise LLMError(
                        f"{errors.get(code, '接口错误')}（{code}），请检查配置或稍后重试"
                    ) from None
                delay = 2**attempt
                if deadline is not None and time.monotonic() + delay >= deadline:
                    raise TimeoutError("重试将超出时间预算")
                time.sleep(delay)
