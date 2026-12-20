"""Sidebar navigation, brand header, theme toggle, and live connection diagnostics."""

from __future__ import annotations

import streamlit as st

from frontend.components.theme import get_active_theme
from frontend.utils.formatting import COLORS, escape_html, render_badge

NAV_ITEMS = [
    ("overview", "📊  Overview"),
    ("monitoring", "📈  Machine Monitoring"),
    ("predictive", "🧠  Predictive Maintenance"),
    ("agents", "🤖  Agent Intelligence"),
    ("approval", "🛡️  Human Approval"),
    ("history", "📜  Execution History"),
    ("twin", "🏭  Digital Twin"),
    ("settings", "⚙️  System Settings"),
]


def render_sidebar(
    *,
    backend_online: bool,
    db_connected: bool,
    pending_count: int,
    last_refresh: str,
    api_url: str,
    demo_mode: bool = False,
) -> str:
    """Render the enterprise navigation sidebar and return the selected page key."""
    label_to_key = {label: key for key, label in NAV_ITEMS}
    labels = [label for _, label in NAV_ITEMS]

    if "selected_nav_label" not in st.session_state:
        st.session_state["selected_nav_label"] = labels[0]
    if "ui_theme" not in st.session_state:
        st.session_state["ui_theme"] = "dark"

    with st.sidebar:
        st.markdown(
            f"""
            <div style="padding:0.2rem 0.1rem 0.85rem 0.1rem;border-bottom:1px solid var(--sf-border);margin-bottom:0.75rem;">
                <div style="display:flex;align-items:center;gap:0.65rem;">
                    <div style="width:34px;height:34px;border-radius:9px;background:{COLORS['accent_blue']};
                        display:flex;align-items:center;justify-content:center;font-size:1.05rem;color:#fff;flex-shrink:0;">
                        ⚡
                    </div>
                    <div style="min-width:0;">
                        <div style="font-size:0.94rem;font-weight:700;color:var(--sf-text-primary);line-height:1.15;">
                            Smart Factory AI
                        </div>
                        <div style="font-size:0.65rem;letter-spacing:0.09em;text-transform:uppercase;color:var(--sf-accent-cyan);font-weight:700;margin-top:2px;">
                            {'Public Demo Sandbox' if demo_mode else 'Operations Platform'}
                        </div>
                    </div>
                </div>
                {f'<div style="margin-top:0.55rem;">{render_badge("warning", "DEMO MODE • Synthetic Data")}</div>' if demo_mode else ''}
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown('<div class="sf-section-label">Workspace</div>', unsafe_allow_html=True)

        selected_label = st.radio(
            label="Navigation",
            options=labels,
            key="selected_nav_label",
            label_visibility="collapsed",
        )

        if pending_count > 0:
            st.markdown(
                f"""
                <div style="margin-top:0.65rem;padding:0.5rem 0.72rem;border-radius:9px;
                    background:rgba(239,68,68,0.10);border:1px solid rgba(239,68,68,0.38);
                    font-size:0.77rem;color:var(--sf-text-primary);display:flex;justify-content:space-between;align-items:center;">
                    <span>Pending Approvals</span>
                    <span class="sf-mono" style="font-weight:700;color:{COLORS['critical']};">{pending_count}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if demo_mode:
            backend_badge = render_badge("disabled", "Disabled (Demo)")
            db_badge = render_badge("pending", "Synthetic Only")
            endpoint_caption = "Mode: Public Demo (no backend / no DB)"
        else:
            backend_badge = render_badge("online" if backend_online else "offline", "Online" if backend_online else "Offline")
            db_badge = render_badge("connected" if db_connected else "unavailable", "Connected" if db_connected else "Offline")
            endpoint_caption = api_url

        st.markdown(
            f"""
            <div class="sf-conn-box">
                <div class="sf-section-label" style="margin-top:0;margin-bottom:0.35rem;">System Status</div>
                <div class="sf-conn-row">
                    <span>FastAPI Backend</span>
                    {backend_badge}
                </div>
                <div class="sf-conn-row">
                    <span>{'Demo Dataset' if demo_mode else 'SQLite Database'}</span>
                    {db_badge}
                </div>
                <div class="sf-conn-row" style="margin-top:0.25rem;padding-top:0.38rem;border-top:1px solid var(--sf-border);">
                    <span>Last Refresh</span>
                    <span class="sf-mono" style="font-size:0.72rem;color:var(--sf-text-primary);">{escape_html(last_refresh)}</span>
                </div>
                <div style="font-size:0.67rem;color:var(--sf-text-muted);margin-top:0.32rem;word-break:break-all;">
                    {escape_html(endpoint_caption)}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("<div style='height:0.5rem'></div>", unsafe_allow_html=True)
        c_ref, c_thm = st.columns([1.35, 1.0])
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
            <div style="margin-top:0.75rem;padding:0.55rem 0.72rem;border-radius:9px;
                background:var(--sf-bg-surface);border:1px solid var(--sf-border);
                font-size:0.7rem;color:var(--sf-text-muted);line-height:1.4;">
                <strong style="color:var(--sf-accent-cyan);">Simulation Safety Mode</strong><br>
                All machine actions are simulated. Critical decisions require explicit human approval.
            </div>
            """,
            unsafe_allow_html=True,
        )

    return label_to_key.get(selected_label, "overview")
