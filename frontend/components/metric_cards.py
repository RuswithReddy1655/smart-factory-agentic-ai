"""Reusable KPI cards, page headers, and empty-state banners."""

from __future__ import annotations

import streamlit as st

from frontend.utils.formatting import COLORS, escape_html


def render_page_header(
    title: str,
    subtitle: str,
    eyebrow: str = "SMART FACTORY CONTROL ROOM",
    right_html: str = "",
) -> None:
    """Render a consistent enterprise header banner at the top of each page."""
    right_block = f'<div class="sf-header-actions">{right_html}</div>' if right_html else ""
    st.markdown(
        f"""
        <div class="sf-page-header">
            <div>
                <div class="sf-eyebrow">{escape_html(eyebrow)}</div>
                <h1 class="sf-page-title">{escape_html(title)}</h1>
                <p class="sf-page-subtitle">{escape_html(subtitle)}</p>
            </div>
            {right_block}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(
    label: str,
    value: str | int | float,
    subtitle: str = "",
    accent: str | None = None,
    icon: str = "",
) -> None:
    """Render a single theme-aware KPI card with tabular numerals."""
    accent_color = accent or COLORS["accent_blue"]
    icon_html = f'<span style="font-size:0.9rem;opacity:0.9;">{icon}</span>' if icon else ""
    sub_html = f'<div class="sf-kpi-sub">{escape_html(subtitle)}</div>' if subtitle else ""
    st.markdown(
        f"""
        <div class="sf-kpi-card" style="--accent:{accent_color};">
            <div class="sf-kpi-label">
                <span>{escape_html(label)}</span>
                {icon_html}
            </div>
            <div class="sf-kpi-value">{escape_html(value)}</div>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state(title: str, description: str) -> None:
    """Render a clean, calm empty-state panel."""
    st.markdown(
        f"""
        <div class="sf-panel" style="text-align:center;padding:1.85rem 1.35rem;border-style:dashed;">
            <div style="font-size:0.98rem;font-weight:650;color:var(--sf-text-primary);margin-bottom:0.3rem;">
                {escape_html(title)}
            </div>
            <div style="font-size:0.84rem;color:var(--sf-text-secondary);max-width:540px;margin:0 auto;line-height:1.45;">
                {escape_html(description)}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
