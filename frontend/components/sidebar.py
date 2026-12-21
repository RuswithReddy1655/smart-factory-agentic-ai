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


def _render_compact_badge(status: str, label: str) -> str:
    """Render a compact status pill optimized for narrow sidebar rows."""
    return render_badge(status, label).replace(
        'class="sf-badge"',
        'class="sf-badge sf-badge-compact"',
    )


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

    # Migrate any previously stored double-spaced nav label cleanly
    if "selected_nav_label" in st.session_state and st.session_state["selected_nav_label"] not in label_to_key:
        st.session_state["selected_nav_label"] = labels[0]
    if "selected_nav_label" not in st.session_state:
        st.session_state["selected_nav_label"] = labels[0]
    if "ui_theme" not in st.session_state:
        st.session_state["ui_theme"] = "dark"

    with st.sidebar:
        demo_pill = (
            f'<div class="sf-sb-demo-pill">{_render_compact_badge("warning", "DEMO MODE • Synthetic")}</div>'
            if demo_mode
            else ""
        )
        st.markdown(
            f"""
            <div class="sf-sb-brand">
                <div class="sf-sb-brand-row">
                    <div class="sf-sb-logo" style="background:{COLORS['accent_blue']};">⚡</div>
                    <div class="sf-sb-brand-text">
                        <div class="sf-sb-title">Smart Factory AI</div>
                        <div class="sf-sb-subtitle">
                            {'Public Demo Sandbox' if demo_mode else 'Operations Platform'}
                        </div>
                    </div>
                </div>
                {demo_pill}
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown('<div class="sf-sb-section">Workspace</div>', unsafe_allow_html=True)

        selected_label = st.radio(
            label="Navigation",
            options=labels,
            key="selected_nav_label",
            label_visibility="collapsed",
        )

        if pending_count > 0:
            st.markdown(
                f"""
                <div class="sf-sb-alert">
                    <span>Pending Approvals</span>
                    <span class="sf-mono sf-sb-alert-count" style="color:{COLORS['critical']};">{pending_count}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if demo_mode:
            backend_badge = _render_compact_badge("disabled", "Disabled in Public Demo")
            db_badge = _render_compact_badge("pending", "Synthetic Demo Data")
            n8n_slack_row = (
                f'<div class="sf-conn-row">'
                f'<span class="sf-conn-label">n8n / Slack</span>'
                f'{_render_compact_badge("disabled", "Disabled in Public Demo")}'
                f'</div>'
            )
            endpoint_caption = "Demo Mode Active • No external APIs"
        else:
            backend_badge = _render_compact_badge(
                "online" if backend_online else "offline",
                "Online" if backend_online else "Offline",
            )
            db_badge = _render_compact_badge(
                "connected" if db_connected else "unavailable",
                "Connected" if db_connected else "Offline",
            )
            n8n_slack_row = ""
            endpoint_caption = api_url

        st.markdown(
            f"""
            <div class="sf-conn-box">
                <div class="sf-sb-section" style="margin:0 0 0.22rem 0;">{'System Status • Demo Mode Active' if demo_mode else 'System Status'}</div>
                <div class="sf-conn-row">
                    <span class="sf-conn-label">FastAPI</span>
                    {backend_badge}
                </div>
                <div class="sf-conn-row">
                    <span class="sf-conn-label">SQLite</span>
                    {db_badge}
                </div>
                {n8n_slack_row}
                <div class="sf-conn-row sf-conn-divider">
                    <span class="sf-conn-label">Last Refresh</span>
                    <span class="sf-mono sf-conn-time">{escape_html(last_refresh)}</span>
                </div>
                <div class="sf-conn-url" title="{escape_html(endpoint_caption)}">
                    {escape_html(endpoint_caption)}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        c_ref, c_thm = st.columns([1.15, 1.0], gap="small")
        with c_ref:
            if st.button("🔄 Refresh", width="stretch", key="sidebar_refresh_btn"):
                st.rerun()
        with c_thm:
            is_dark = get_active_theme() == "dark"
            if st.button("☀️ Light" if is_dark else "🌙 Dark", width="stretch", key="sidebar_theme_btn"):
                st.session_state["ui_theme"] = "light" if is_dark else "dark"
                st.rerun()

        st.markdown(
            """
            <div class="sf-safety-box">
                <div class="sf-safety-title">Simulation Safety Mode</div>
                <div class="sf-safety-text">
                    All machine actions are simulated. Critical decisions require explicit human approval.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    return label_to_key.get(selected_label, "overview")
