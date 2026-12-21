"""Compact, responsive sidebar navigation, theme toggle, and live system status."""

from __future__ import annotations

import streamlit as st

from frontend.components.theme import get_active_theme
from frontend.utils.formatting import COLORS, escape_html, render_badge

NAV_ITEMS = [
    ("overview", "📊 Overview"),
    ("monitoring", "📈 Machine Monitoring"),
    ("predictive", "🧠 Predictive Maintenance"),
    ("agents", "🤖 Agent Intelligence"),
    ("approval", "🛡️ Human Approval"),
    ("history", "📜 Execution History"),
    ("twin", "🏭 Digital Twin"),
    ("settings", "⚙️ System Settings"),
]


def _render_compact_badge(status: str, label: str, title: str = "") -> str:
    """Render a compact status pill that never overflows narrow sidebar rows."""
    badge = render_badge(status, label).replace(
        'class="sf-badge"',
        'class="sf-badge sf-badge-compact"',
    )
    if title:
        badge = badge.replace("<span ", f'<span title="{escape_html(title)}" ', 1)
    return badge


def _render_html(html: str) -> None:
    """Render HTML as a flat single stream so CommonMark never creates raw code blocks."""
    cleaned = "".join(line.strip() for line in html.splitlines() if line.strip())
    st.markdown(cleaned, unsafe_allow_html=True)


def render_sidebar(
    *,
    backend_online: bool,
    db_connected: bool,
    pending_count: int,
    last_refresh: str,
    api_url: str,
    demo_mode: bool = False,
) -> str:
    """Render the responsive navigation sidebar/drawer and return the selected page key."""
    label_to_key = {label: key for key, label in NAV_ITEMS}
    labels = [label for _, label in NAV_ITEMS]

    if "selected_nav_label" not in st.session_state or st.session_state["selected_nav_label"] not in label_to_key:
        st.session_state["selected_nav_label"] = labels[0]
    if "ui_theme" not in st.session_state:
        st.session_state["ui_theme"] = "dark"

    with st.sidebar:
        demo_pill = (
            f'<div class="sf-sb-demo-pill">{_render_compact_badge("warning", "PUBLIC DEMO MODE", "Synthetic data only; live backend disabled")}</div>'
            if demo_mode
            else ""
        )
        _render_html(
            f'<div class="sf-sb-brand">'
            f'<div class="sf-sb-brand-row">'
            f'<div class="sf-sb-logo" style="background:{COLORS["accent_blue"]};">⚡</div>'
            f'<div class="sf-sb-brand-text">'
            f'<div class="sf-sb-title">Smart Factory AI</div>'
            f'<div class="sf-sb-subtitle">{"Synthetic Sandbox" if demo_mode else "Operations Platform"}</div>'
            f'</div>'
            f'</div>'
            f'{demo_pill}'
            f'</div>'
        )

        st.markdown('<div class="sf-sb-section">Workspace</div>', unsafe_allow_html=True)

        selected_label = st.radio(
            label="Navigation",
            options=labels,
            key="selected_nav_label",
            label_visibility="collapsed",
        )

        if pending_count > 0:
            _render_html(
                f'<div class="sf-sb-alert">'
                f'<span>Pending Approvals</span>'
                f'<span class="sf-mono sf-sb-alert-count" style="color:{COLORS["critical"]};">{pending_count}</span>'
                f'</div>'
            )

        if demo_mode:
            status_rows = (
                f'<div class="sf-conn-row"><span class="sf-conn-label">Application</span>{_render_compact_badge("online", "Online")}</div>'
                f'<div class="sf-conn-row"><span class="sf-conn-label">Data Source</span>{_render_compact_badge("pending", "Synthetic", "Synthetic Demo Data")}</div>'
                f'<div class="sf-conn-row"><span class="sf-conn-label">FastAPI</span>{_render_compact_badge("disabled", "Disabled", "Local Integration Disabled")}</div>'
                f'<div class="sf-conn-row"><span class="sf-conn-label">SQLite</span>{_render_compact_badge("disabled", "Not Connected", "Private Database Not Connected")}</div>'
                f'<div class="sf-conn-row"><span class="sf-conn-label">n8n / Slack</span>{_render_compact_badge("disabled", "Disabled", "Local Integration Disabled")}</div>'
                f'<div class="sf-conn-row"><span class="sf-conn-label">Actions</span>{_render_compact_badge("warning", "Sim Only", "Simulation Only")}</div>'
            )
            footer_note = '<div class="sf-conn-url">Public Demo – Local Integrations Disabled</div>'
        else:
            backend_badge = _render_compact_badge(
                "online" if backend_online else "offline",
                "Online" if backend_online else "Offline",
            )
            db_badge = _render_compact_badge(
                "connected" if db_connected else "unavailable",
                "Connected" if db_connected else "Offline",
            )
            status_rows = (
                f'<div class="sf-conn-row"><span class="sf-conn-label">Application</span>{_render_compact_badge("online", "Online")}</div>'
                f'<div class="sf-conn-row"><span class="sf-conn-label">FastAPI</span>{backend_badge}</div>'
                f'<div class="sf-conn-row"><span class="sf-conn-label">SQLite</span>{db_badge}</div>'
            )
            footer_note = ""

        _render_html(
            f'<div class="sf-conn-box">'
            f'<div class="sf-sb-section" style="margin:0 0 0.3rem 0;padding:0;">System Status</div>'
            f'{status_rows}'
            f'<div class="sf-conn-row sf-conn-divider">'
            f'<span class="sf-conn-label">Last Refresh</span>'
            f'<span class="sf-mono sf-conn-time">{escape_html(last_refresh)}</span>'
            f'</div>'
            f'{footer_note}'
            f'</div>'
        )

        c_ref, c_thm = st.columns([1.15, 1.0], gap="small")
        with c_ref:
            if st.button("🔄 Refresh", width="stretch", key="sidebar_refresh_btn"):
                st.session_state["_force_health_refresh"] = True
                st.rerun()
        with c_thm:
            is_dark = get_active_theme() == "dark"
            if st.button("☀️ Light" if is_dark else "🌙 Dark", width="stretch", key="sidebar_theme_btn"):
                st.session_state["ui_theme"] = "light" if is_dark else "dark"
                st.rerun()

        _render_html(
            '<div class="sf-safety-box">'
            '<div class="sf-safety-title">Simulation Safety Mode</div>'
            '<div class="sf-safety-text">'
            'All machine actions are simulated. Critical decisions require explicit human approval.'
            '</div>'
            '</div>'
        )

    return label_to_key.get(selected_label, "overview")
