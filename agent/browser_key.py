"""Browser-managed credential entry for a single Streamlit visitor session."""

from pathlib import Path

import streamlit as st


_HTML = """
<label for="visitor-key">DeepSeek API Key</label>
<input id="visitor-key" type="password" autocomplete="off"
       spellcheck="false" autocapitalize="off" disabled>
<label class="remember">
  <input type="checkbox" id="remember-key" disabled>
  <span>在当前浏览器记住 API Key（仅存本机浏览器，公用电脑勿勾选）</span>
</label>
<button id="clear-key" type="button" disabled>清除本机保存的 Key</button>
<small role="status" aria-live="polite">正在读取浏览器设置…</small>
"""

_CSS = """
:host { display: grid; gap: .55rem; font-family: var(--st-font); }
label { font-size: .875rem; }
#visitor-key, button {
  box-sizing: border-box;
  border: 1px solid var(--st-border-color);
  border-radius: .5rem;
  padding: .45rem .65rem;
  background: var(--st-background-color);
  color: var(--st-text-color);
  font: inherit;
}
#visitor-key { width: 100%; }
.remember { display: flex; align-items: flex-start; gap: .5rem; }
.remember input { margin-top: .2rem; accent-color: var(--st-primary-color); }
button { justify-self: start; cursor: pointer; font-size: .875rem; }
:disabled { cursor: default; opacity: .55; }
small:empty { display: none; }
"""

_JS = Path(__file__).with_suffix(".mjs").read_text(encoding="utf8")


def render_browser_key(session_id):
    component = st.components.v2.component(
        "workbench_visitor_key", html=_HTML, css=_CSS, js=_JS
    )
    result = component(
        key="visitor_api_key",
        data={"session": session_id},
        default={"api_key": ""},
        on_api_key_change=lambda: None,
    )
    return result.api_key.strip() if isinstance(result.api_key, str) else ""
