"""Reusable KPI cards, page headers, and empty-state banners."""

from __future__ import annotations

import streamlit as st

from frontend.utils.formatting import COLORS, escape_html


def _render_html(html: str) -> None:
    """Render HTML cleanly on a single stripped stream so CommonMark never creates code blocks."""
    cleaned = "".join(line.strip() for line in html.splitlines() if line.strip())
    st.markdown(cleaned, unsafe_allow_html=True)


def render_page_header(
    title: str,
    subtitle: str,
    eyebrow: str = "SMART FACTORY CONTROL ROOM",
    right_html: str = "",
) -> None:
    """Render a consistent enterprise header banner at the top of each page."""
    right_block = f'<div class="sf-header-actions">{right_html}</div>' if right_html else ""
    _render_html(
        f'<div class="sf-page-header">'
        f'<div>'
        f'<div class="sf-eyebrow">{escape_html(eyebrow)}</div>'
        f'<h1 class="sf-page-title">{escape_html(title)}</h1>'
        f'<p class="sf-page-subtitle">{escape_html(subtitle)}</p>'
        f'</div>'
        f'{right_block}'
        f'</div>'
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
    _render_html(
        f'<div class="sf-kpi-card" style="--accent:{accent_color};">'
        f'<div class="sf-kpi-label">'
        f'<span>{escape_html(label)}</span>'
        f'{icon_html}'
        f'</div>'
        f'<div class="sf-kpi-value">{escape_html(value)}</div>'
        f'{sub_html}'
        f'</div>'
    )


def render_empty_state(title: str, description: str) -> None:
    """Render a clean, calm empty-state panel."""
    _render_html(
        f'<div class="sf-panel" style="text-align:center;padding:1.85rem 1.35rem;border-style:dashed;">'
        f'<div style="font-size:0.98rem;font-weight:650;color:var(--sf-text-primary);margin-bottom:0.3rem;">'
        f'{escape_html(title)}'
        f'</div>'
        f'<div style="font-size:0.84rem;color:var(--sf-text-secondary);max-width:540px;margin:0 auto;line-height:1.45;">'
        f'{escape_html(description)}'
        f'</div>'
        f'</div>'
    )
