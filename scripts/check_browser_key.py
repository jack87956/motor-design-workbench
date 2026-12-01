"""Real-browser regression for visitor Key handling. Requires Playwright with Chromium."""

import argparse
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


REMEMBER_LABEL = "在当前浏览器记住 API Key（仅存本机浏览器，公用电脑勿勾选）"
FIXTURE_KEY = "browser-only-fixture-key"
CHANGED_KEY = "revised-browser-fixture"
RECORD = "motor-design-workbench:deepseek-key:v1"
HYDRATION_PAUSE = """
(() => {
    const original = SubtleCrypto.prototype.decrypt;
    const resume = new Promise(resolve => { window.resumeKeyRead = resolve; });
    SubtleCrypto.prototype.decrypt = async function (...args) {
        window.keyReadPending = true;
        await resume;
        return original.apply(this, args);
    };
})();
"""


def controls(page, *, ready=True):
    deadline = monotonic() + 45
    host = urlsplit(page.url).netloc
    while monotonic() < deadline:
        for frame in page.frames:
            if urlsplit(frame.url).netloc != host:
                continue
            sidebar = frame.get_by_test_id("stSidebar")
            settings = sidebar.get_by_text("⚙️ 模型与 API 设置", exact=True)
            if not settings.is_visible():
                continue
            field = sidebar.get_by_label("DeepSeek API Key", exact=True)
            if not field.is_visible():
                settings.click()
            remember = sidebar.get_by_role("checkbox", name=REMEMBER_LABEL, exact=True)
            expect(remember).to_be_visible()
            if ready:
                expect(field).to_be_enabled()
            return frame, field, remember
        page.wait_for_timeout(200)
    raise AssertionError("工作台的模型与 API 设置加载超时")


def record(frame):
    return frame.evaluate("(name) => localStorage.getItem(name)", RECORD)


def expect_empty(frame, field, remember):
    expect(field).to_have_attribute("type", "password")
    expect(field).to_have_value("")
    expect(remember).not_to_be_checked()
    assert record(frame) is None
    expect(frame.get_by_test_id("stSidebar").get_by_text("正在读取浏览器设置…", exact=True)).to_have_count(0)


def remember_key(frame, field, remember, value):
    field.fill(value)
    remember.check()
    expect(frame.get_by_role("status").filter(has_text="已在此浏览器记住 Key")).to_be_visible()
    stored = record(frame)
    assert stored and value not in stored
    return stored


def check_browser(url):
    with sync_playwright() as playwright, TemporaryDirectory(prefix="workbench-qa-") as profile_dir:
        browser_options = {"locale": "zh-CN", "viewport": {"width": 1440, "height": 980}}
        with playwright.chromium.launch_persistent_context(profile_dir, **browser_options) as profile:
            page = profile.pages[0]
            request_urls = []
            page.on("request", lambda request: request_urls.append(request.url))
            page.on("websocket", lambda websocket: request_urls.append(websocket.url))
            page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            frame, field, remember = controls(page)
            expect_empty(frame, field, remember)
            field.fill(FIXTURE_KEY)
            assert record(frame) is None
            page.reload(wait_until="domcontentloaded")
            frame, field, remember = controls(page)
            expect_empty(frame, field, remember)
            print("PASS: fresh and unremembered sessions stay empty after reload", flush=True)

            stored = remember_key(frame, field, remember, FIXTURE_KEY)
            profile.add_init_script(HYDRATION_PAUSE)
            page.reload(wait_until="domcontentloaded")
            frame, field, remember = controls(page, ready=False)
            frame.wait_for_function("window.keyReadPending === true")
            expect(field).to_be_disabled()
            expect(field).to_have_value("")
            assert record(frame) == stored
            frame.evaluate("window.resumeKeyRead()")
            expect(field).to_have_value(FIXTURE_KEY)
            expect(remember).to_be_checked()
            print("PASS: delayed hydration preserves and restores the saved Key", flush=True)

            field.fill(CHANGED_KEY)
            frame.wait_for_function(
                "([name, previous]) => localStorage.getItem(name) !== previous",
                arg=[RECORD, stored],
            )
            expect(frame.get_by_role("status").filter(has_text="已在此浏览器记住 Key")).to_be_visible()
            assert CHANGED_KEY not in record(frame)
            assert all(FIXTURE_KEY not in route and CHANGED_KEY not in route for route in request_urls)

        # Relaunch the same normal browser profile; the delay hook was document-local.
        with playwright.chromium.launch_persistent_context(profile_dir, **browser_options) as profile:
            page = profile.pages[0]
            page.goto(url, wait_until="domcontentloaded")
            frame, field, remember = controls(page)
            expect(field).to_have_value(CHANGED_KEY)
            expect(remember).to_be_checked()
            print("PASS: edited Key restores after closing and reopening the browser", flush=True)

            with playwright.chromium.launch() as other_browser:
                with other_browser.new_context(**browser_options) as other_context:
                    other_page = other_context.new_page()
                    other_page.goto(url, wait_until="domcontentloaded")
                    expect_empty(*controls(other_page))
            print("PASS: independent anonymous context has an empty Key", flush=True)

            remember.uncheck()
            assert record(frame) is None
            expect(field).to_have_value(CHANGED_KEY)
            page.reload(wait_until="domcontentloaded")
            frame, field, remember = controls(page)
            expect_empty(frame, field, remember)
            print("PASS: unchecking removes the saved Key immediately", flush=True)

            remember_key(frame, field, remember, FIXTURE_KEY)
            field.fill("")
            assert record(frame) is None
            page.reload(wait_until="domcontentloaded")
            frame, field, remember = controls(page)
            expect_empty(frame, field, remember)
            print("PASS: manually emptying the input removes the saved Key", flush=True)

            remember_key(frame, field, remember, FIXTURE_KEY)
            frame.get_by_role("button", name="清除本机保存的 Key", exact=True).click()
            expect_empty(frame, field, remember)
            page.reload(wait_until="domcontentloaded")
            expect_empty(*controls(page))
            print("PASS: clear button empties the current session and browser storage", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="A running public-mode workbench URL")
    expect.set_options(timeout=15_000)
    check_browser(parser.parse_args().url)
