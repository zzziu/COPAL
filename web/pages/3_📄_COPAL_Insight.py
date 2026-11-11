"""COPAL Insight - Analysis Result → Scientific Paper Page"""
import sys
from pathlib import Path

# --- Resolve module conflict ---
# Streamlit auto-adds pages dir & web/ dir to sys.path, which makes
# `web/config.py` (single file) shadow the root `config/` package,
# causing `config.settings` ModuleNotFoundError.
# Fix: prepend project root to sys.path AND purge any cached 'config' module
# that points to the wrong location.
_PROJECT_ROOT = Path(__file__).parent.parent.parent
_ROOT_STR = str(_PROJECT_ROOT)
if _ROOT_STR in sys.path:
    sys.path.remove(_ROOT_STR)
sys.path.insert(0, _ROOT_STR)

# Purge pre-cached 'config' module if it resolves to web/config.py
_cached_config = sys.modules.get("config")
if _cached_config and getattr(_cached_config, "__file__", "").endswith("web/config.py"):
    del sys.modules["config"]

import streamlit as st  # noqa: F401  (used implicitly by sub-renderers)

# st.set_page_config is owned by app.py (the navigation entry). When pages
# are loaded via st.Page, Streamlit forbids a second set_page_config call.

from web.components.footer import apply_sidebar_theme
from web.components.top_nav import render_top_nav
from web.components.insight_form import render_insight_page

apply_sidebar_theme()
render_top_nav(current="insight")

# Insight content
render_insight_page()
