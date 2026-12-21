"""Enterprise design system and responsive CSS theme for the Smart Factory dashboard.

Supports the primary dark industrial theme and an optional clean light enterprise theme
via CSS custom properties so components, cards, badges, and tables stay consistent
across desktop, laptop, tablet, and mobile viewports.
"""

from __future__ import annotations

import streamlit as st

DARK_TOKENS = {
    "bg_canvas": "#09111e",
    "bg_sidebar": "#0c1626",
    "bg_surface": "#111c2e",
    "bg_surface_alt": "#162339",
    "bg_surface_hover": "#1b2b45",
    "border": "#22334d",
    "border_strong": "#32496b",
    "text_primary": "#edf2f7",
    "text_secondary": "#9fb0c6",
    "text_muted": "#6e829e",
    "shadow": "0 4px 16px rgba(2, 8, 20, 0.32)",
    "header_bg": "rgba(9, 17, 30, 0.88)",
    "code_bg": "#16243a",
    "plot_bg": "rgba(12, 22, 38, 0.55)",
    "grid_line": "#1d2e47",
    "axis_line": "#2b4263",
}

LIGHT_TOKENS = {
    "bg_canvas": "#f3f6fa",
    "bg_sidebar": "#ffffff",
    "bg_surface": "#ffffff",
    "bg_surface_alt": "#f8fafc",
    "bg_surface_hover": "#eef2f7",
    "border": "#d8e1ec",
    "border_strong": "#b8c7da",
    "text_primary": "#0f172a",
    "text_secondary": "#475569",
    "text_muted": "#64748b",
    "shadow": "0 2px 10px rgba(15, 23, 42, 0.06)",
    "header_bg": "rgba(243, 246, 250, 0.92)",
    "code_bg": "#eef2f7",
    "plot_bg": "rgba(248, 250, 252, 0.9)",
    "grid_line": "#e2e8f0",
    "axis_line": "#cbd5e1",
}


def get_active_theme() -> str:
    """Return active UI theme key ('dark' or 'light')."""
    theme = str(st.session_state.get("ui_theme", "dark")).lower()
    return "light" if theme == "light" else "dark"


def get_theme_tokens() -> dict[str, str]:
    """Return CSS/chart color tokens matching the active UI theme."""
    return LIGHT_TOKENS if get_active_theme() == "light" else DARK_TOKENS


def inject_theme() -> None:
    """Inject enterprise SCADA CSS tokens, components, and responsive rules."""
    t = get_theme_tokens()
    is_light = get_active_theme() == "light"
    accent_blue = "#2563eb"
    accent_cyan = "#0891b2" if is_light else "#22d3ee"
    nav_active_bg = "rgba(37, 99, 235, 0.10)" if is_light else "rgba(37, 99, 235, 0.18)"
    nav_active_border = "rgba(37, 99, 235, 0.42)" if is_light else "rgba(59, 130, 246, 0.55)"

    st.markdown(
        f"""
        <style>
        :root {{
            --sf-bg-canvas: {t['bg_canvas']};
            --sf-bg-sidebar: {t['bg_sidebar']};
            --sf-bg-surface: {t['bg_surface']};
            --sf-bg-surface-alt: {t['bg_surface_alt']};
            --sf-bg-surface-hover: {t['bg_surface_hover']};
            --sf-border: {t['border']};
            --sf-border-strong: {t['border_strong']};
            --sf-text-primary: {t['text_primary']};
            --sf-text-secondary: {t['text_secondary']};
            --sf-text-muted: {t['text_muted']};
            --sf-shadow: {t['shadow']};
            --sf-accent-blue: {accent_blue};
            --sf-accent-cyan: {accent_cyan};
            --sf-code-bg: {t['code_bg']};
        }}

        /* App canvas */
        .stApp {{
            background-color: var(--sf-bg-canvas);
            color: var(--sf-text-primary);
            font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
            overflow-x: hidden;
        }}

        .block-container {{
            padding-top: 1.25rem;
            padding-bottom: 2.5rem;
            padding-left: 1.75rem;
            padding-right: 1.75rem;
            max-width: 1460px;
        }}

        /* Top header chrome */
        header[data-testid="stHeader"] {{
            background: {t['header_bg']};
            backdrop-filter: blur(8px);
            border-bottom: 1px solid var(--sf-border);
        }}

        /* Sidebar shell */
        section[data-testid="stSidebar"] {{
            background-color: var(--sf-bg-sidebar);
            border-right: 1px solid var(--sf-border);
            transition: width 0.2s ease, transform 0.2s ease;
        }}
        section[data-testid="stSidebar"] > div:first-child {{
            padding: 0.7rem 0.72rem 0.85rem 0.72rem;
        }}
        section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {{
            padding-top: 0.55rem;
            padding-bottom: 0.75rem;
        }}
        section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{
            gap: 0.38rem !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stElementContainer"] {{
            margin-bottom: 0 !important;
        }}

        /* Sidebar header / collapse controls */
        button[data-testid="stSidebarCollapseButton"],
        button[data-testid="stExpandSidebarButton"],
        [data-testid="stSidebarCollapsedControl"] button {{
            border-radius: 8px !important;
            border: 1px solid var(--sf-border) !important;
            background-color: var(--sf-bg-surface) !important;
            color: var(--sf-text-primary) !important;
            min-width: 2rem !important;
            min-height: 2rem !important;
            transition: border-color 0.14s ease, background-color 0.14s ease;
        }}
        button[data-testid="stSidebarCollapseButton"]:hover,
        button[data-testid="stExpandSidebarButton"]:hover,
        [data-testid="stSidebarCollapsedControl"] button:hover {{
            border-color: var(--sf-accent-cyan) !important;
            background-color: var(--sf-bg-surface-hover) !important;
        }}

        /* Sidebar brand */
        .sf-sb-brand {{
            padding: 0.1rem 0.05rem 0.55rem 0.05rem;
            border-bottom: 1px solid var(--sf-border);
            margin-bottom: 0.1rem;
        }}
        .sf-sb-brand-row {{
            display: flex;
            align-items: center;
            gap: 0.52rem;
        }}
        .sf-sb-logo {{
            width: 30px;
            height: 30px;
            border-radius: 8px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 0.92rem;
            color: #ffffff;
            flex-shrink: 0;
        }}
        .sf-sb-brand-text {{
            min-width: 0;
        }}
        .sf-sb-title {{
            font-size: 0.88rem;
            font-weight: 700;
            color: var(--sf-text-primary);
            line-height: 1.15;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        .sf-sb-subtitle {{
            font-size: 0.62rem;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: var(--sf-accent-cyan);
            font-weight: 700;
            margin-top: 1px;
            line-height: 1.15;
        }}
        .sf-sb-demo-pill {{
            margin-top: 0.38rem;
        }}
        .sf-sb-section {{
            font-size: 0.63rem;
            text-transform: uppercase;
            letter-spacing: 0.09em;
            color: var(--sf-text-muted);
            font-weight: 700;
            padding: 0.12rem 0.15rem 0 0.15rem;
            line-height: 1.2;
        }}

        /* Compact, consistent sidebar radio navigation */
        section[data-testid="stSidebar"] div[role="radiogroup"] {{
            gap: 0.16rem !important;
            display: flex !important;
            flex-direction: column !important;
        }}
        section[data-testid="stSidebar"] div[role="radiogroup"] label {{
            display: flex !important;
            align-items: center !important;
            background: transparent;
            border: 1px solid transparent;
            border-radius: 8px;
            padding: 0.34rem 0.6rem !important;
            min-height: 34px !important;
            margin: 0 !important;
            width: 100%;
            cursor: pointer;
            transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
        }}
        section[data-testid="stSidebar"] div[role="radiogroup"] label p {{
            font-size: 0.81rem !important;
            line-height: 1.25 !important;
            margin: 0 !important;
            color: var(--sf-text-secondary) !important;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {{
            background: var(--sf-bg-surface-hover);
            border-color: var(--sf-border);
        }}
        section[data-testid="stSidebar"] div[role="radiogroup"] label:hover p {{
            color: var(--sf-text-primary) !important;
        }}
        section[data-testid="stSidebar"] div[role="radiogroup"] label:focus-within {{
            outline: 2px solid var(--sf-accent-cyan);
            outline-offset: 1px;
        }}
        section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {{
            background: {nav_active_bg};
            border-color: {nav_active_border};
            box-shadow: inset 3px 0 0 var(--sf-accent-cyan);
        }}
        section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) p {{
            color: var(--sf-text-primary) !important;
            font-weight: 600 !important;
        }}
        /* Hide native radio dot circle completely */
        section[data-testid="stSidebar"] div[role="radiogroup"] label > div:first-child {{
            display: none !important;
        }}

        /* Compact pending approvals indicator */
        .sf-sb-alert {{
            padding: 0.36rem 0.62rem;
            border-radius: 8px;
            background: rgba(239, 68, 68, 0.10);
            border: 1px solid rgba(239, 68, 68, 0.35);
            font-size: 0.74rem;
            color: var(--sf-text-primary);
            display: flex;
            justify-content: space-between;
            align-items: center;
            line-height: 1.2;
        }}
        .sf-sb-alert-count {{
            font-weight: 700;
            font-size: 0.76rem;
        }}

        /* Keep sidebar Refresh / Theme buttons compact & side-by-side even on mobile */
        section[data-testid="stSidebar"] div[data-testid="stHorizontalBlock"] {{
            flex-wrap: nowrap !important;
            gap: 0.4rem !important;
        }}
        section[data-testid="stSidebar"] div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {{
            min-width: 0 !important;
            flex: 1 1 0 !important;
        }}
        section[data-testid="stSidebar"] .stButton > button {{
            min-height: 2rem !important;
            height: 2rem !important;
            padding: 0.18rem 0.4rem !important;
            font-size: 0.74rem !important;
            border-radius: 7px !important;
            white-space: nowrap !important;
        }}
        section[data-testid="stSidebar"] .stButton > button p {{
            font-size: 0.74rem !important;
            line-height: 1.1 !important;
            margin: 0 !important;
        }}

        /* Compact safety notice */
        .sf-safety-box {{
            padding: 0.48rem 0.62rem;
            border-radius: 8px;
            background-color: var(--sf-bg-surface);
            border: 1px solid var(--sf-border);
            border-left: 2.5px solid var(--sf-accent-cyan);
        }}
        .sf-safety-title {{
            font-size: 0.68rem;
            font-weight: 700;
            color: var(--sf-accent-cyan);
            line-height: 1.25;
            margin-bottom: 0.12rem;
        }}
        .sf-safety-text {{
            font-size: 0.67rem;
            color: var(--sf-text-muted);
            line-height: 1.32;
        }}

        /* Typography hierarchy */
        h1, h2, h3, h4, h5, h6 {{
            color: var(--sf-text-primary) !important;
            letter-spacing: -0.015em;
        }}
        h4 {{
            font-size: 1.02rem !important;
            font-weight: 650 !important;
            margin-top: 0.35rem !important;
            margin-bottom: 0.5rem !important;
        }}
        h5 {{
            font-size: 0.9rem !important;
            font-weight: 650 !important;
        }}
        p, li, span, label {{
            color: var(--sf-text-secondary);
        }}
        .stCaption, [data-testid="stCaptionContainer"] p {{
            color: var(--sf-text-muted) !important;
            font-size: 0.78rem !important;
        }}

        /* Light/dark-safe overrides for Streamlit inputs & selects */
        div[data-testid="stTextInput"] input,
        div[data-testid="stSelectbox"] > div > div,
        div[data-testid="stMultiSelect"] > div > div {{
            background-color: var(--sf-bg-surface) !important;
            border-color: var(--sf-border) !important;
            color: var(--sf-text-primary) !important;
            border-radius: 8px !important;
        }}
        div[data-testid="stTextInput"] input:focus,
        div[data-testid="stSelectbox"] > div > div:focus-within {{
            border-color: var(--sf-accent-blue) !important;
        }}

        /* Native bordered containers styled as enterprise cards */
        div[data-testid="stVerticalBlockBorderWrapper"] {{
            background-color: var(--sf-bg-surface);
            border: 1px solid var(--sf-border) !important;
            border-radius: 12px !important;
            box-shadow: var(--sf-shadow);
            padding: 0.95rem 1.1rem !important;
            margin-bottom: 0.7rem;
        }}

        /* Page header */
        .sf-page-header {{
            display: flex;
            align-items: flex-end;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.75rem 1rem;
            padding-bottom: 0.85rem;
            margin-bottom: 1.05rem;
            border-bottom: 1px solid var(--sf-border);
        }}
        .sf-page-title {{
            font-size: 1.48rem;
            font-weight: 700;
            color: var(--sf-text-primary);
            margin: 0;
            line-height: 1.2;
        }}
        .sf-page-subtitle {{
            font-size: 0.86rem;
            color: var(--sf-text-secondary);
            margin: 0.25rem 0 0 0;
            max-width: 780px;
        }}
        .sf-eyebrow {{
            font-size: 0.68rem;
            text-transform: uppercase;
            letter-spacing: 0.11em;
            color: var(--sf-accent-cyan);
            font-weight: 700;
            margin-bottom: 0.2rem;
        }}
        .sf-header-actions {{
            display: flex;
            align-items: center;
            gap: 0.5rem;
            flex-wrap: wrap;
        }}

        /* Badges */
        .sf-badge {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 2px 10px;
            border-radius: 999px;
            font-size: 0.73rem;
            font-weight: 600;
            letter-spacing: 0.015em;
            border: 1px solid transparent;
            white-space: nowrap;
            line-height: 1.45;
        }}
        .sf-badge-compact {{
            padding: 1px 7px;
            font-size: 0.65rem;
            gap: 4px;
            line-height: 1.35;
        }}
        .sf-badge-compact .sf-badge-dot {{
            width: 5px;
            height: 5px;
        }}
        .sf-badge-dot {{
            width: 6px;
            height: 6px;
            border-radius: 50%;
            flex-shrink: 0;
        }}

        /* KPI card */
        .sf-kpi-card {{
            background-color: var(--sf-bg-surface);
            border: 1px solid var(--sf-border);
            border-top: 3px solid var(--accent, var(--sf-accent-blue));
            border-radius: 12px;
            padding: 0.9rem 1.05rem;
            box-shadow: var(--sf-shadow);
            height: 100%;
            min-height: 106px;
            transition: border-color 0.15s ease;
        }}
        .sf-kpi-card:hover {{
            border-color: var(--sf-border-strong);
        }}
        .sf-kpi-label {{
            font-size: 0.7rem;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: var(--sf-text-muted);
            font-weight: 650;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.4rem;
            margin-bottom: 0.4rem;
        }}
        .sf-kpi-value {{
            font-size: 1.58rem;
            font-weight: 700;
            color: var(--sf-text-primary);
            font-variant-numeric: tabular-nums;
            line-height: 1.15;
            word-break: break-word;
        }}
        .sf-kpi-sub {{
            font-size: 0.75rem;
            color: var(--sf-text-secondary);
            margin-top: 0.3rem;
            line-height: 1.3;
        }}

        /* Structured content panel */
        .sf-panel {{
            background-color: var(--sf-bg-surface);
            border: 1px solid var(--sf-border);
            border-radius: 12px;
            padding: 1rem 1.15rem;
            box-shadow: var(--sf-shadow);
            margin-bottom: 0.75rem;
        }}
        .sf-panel-title {{
            font-size: 0.9rem;
            font-weight: 650;
            color: var(--sf-text-primary);
            margin-bottom: 0.55rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.45rem 0.6rem;
        }}

        /* Responsive metadata grids inside panels */
        .sf-meta-grid {{
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.65rem 0.8rem;
            font-size: 0.8rem;
        }}
        .sf-meta-grid-3 {{
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 0.65rem 0.8rem;
            font-size: 0.8rem;
        }}
        .sf-meta-grid-2 {{
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 0.65rem 0.8rem;
            font-size: 0.8rem;
        }}
        .sf-meta-label {{
            font-size: 0.68rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: var(--sf-text-muted);
            font-weight: 600;
            margin-bottom: 0.12rem;
        }}
        .sf-meta-value {{
            color: var(--sf-text-primary);
            font-weight: 550;
            word-break: break-word;
        }}

        /* Alert rows */
        .sf-alert-row {{
            background-color: var(--sf-bg-surface);
            border: 1px solid var(--sf-border);
            border-left: 3px solid var(--sev-color, #ef4444);
            border-radius: 9px;
            padding: 0.7rem 0.9rem;
            margin-bottom: 0.5rem;
        }}
        .sf-alert-title {{
            font-size: 0.84rem;
            font-weight: 650;
            color: var(--sf-text-primary);
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.4rem;
        }}
        .sf-alert-body {{
            font-size: 0.8rem;
            color: var(--sf-text-secondary);
            margin-top: 0.25rem;
            line-height: 1.45;
        }}

        /* Monospace tokens */
        .sf-mono {{
            font-family: "JetBrains Mono", "SF Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
            font-size: 0.79rem;
        }}
        .sf-chip {{
            display: inline-block;
            font-family: "JetBrains Mono", "SF Mono", ui-monospace, Menlo, monospace;
            font-size: 0.7rem;
            padding: 2px 8px;
            border-radius: 6px;
            background: var(--sf-code-bg);
            border: 1px solid var(--sf-border);
            color: var(--sf-accent-cyan);
        }}

        /* Agent pipeline flow */
        .sf-pipeline-wrap {{
            display: grid;
            grid-template-columns: repeat(6, minmax(135px, 1fr));
            gap: 0.55rem;
            overflow-x: auto;
            padding: 0.25rem 0 0.4rem 0;
        }}
        .sf-pipe-node {{
            background-color: var(--sf-bg-surface);
            border: 1px solid var(--sf-border);
            border-top: 3px solid var(--node-color, var(--sf-accent-cyan));
            border-radius: 10px;
            padding: 0.72rem 0.8rem;
            box-shadow: var(--sf-shadow);
            position: relative;
        }}
        .sf-pipe-step {{
            font-size: 0.65rem;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            color: var(--sf-text-muted);
            font-weight: 700;
            margin-bottom: 0.2rem;
        }}

        /* Compact sidebar connection panel */
        .sf-conn-box {{
            background-color: var(--sf-bg-surface);
            border: 1px solid var(--sf-border);
            border-radius: 9px;
            padding: 0.52rem 0.64rem;
            overflow: hidden;
        }}
        .sf-conn-row {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.4rem;
            padding: 0.16rem 0;
            font-size: 0.73rem;
            color: var(--sf-text-secondary);
            line-height: 1.25;
        }}
        .sf-conn-label {{
            min-width: 0;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        .sf-conn-divider {{
            margin-top: 0.18rem;
            padding-top: 0.28rem;
            border-top: 1px solid var(--sf-border);
        }}
        .sf-conn-time {{
            font-size: 0.69rem;
            color: var(--sf-text-primary);
            white-space: nowrap;
        }}
        .sf-conn-url {{
            font-size: 0.64rem;
            color: var(--sf-text-muted);
            margin-top: 0.18rem;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* Buttons */
        .stButton > button {{
            border-radius: 8px;
            font-weight: 600;
            font-size: 0.84rem;
            border: 1px solid var(--sf-border-strong);
            background-color: var(--sf-bg-surface-alt);
            color: var(--sf-text-primary);
            min-height: 2.35rem;
            transition: border-color 0.14s ease, background-color 0.14s ease;
        }}
        .stButton > button:hover:not(:disabled) {{
            border-color: var(--sf-accent-blue);
            background-color: var(--sf-bg-surface-hover);
            color: var(--sf-text-primary);
        }}
        .stButton > button[kind="primary"] {{
            background-color: var(--sf-accent-blue);
            border-color: var(--sf-accent-blue);
            color: #ffffff;
        }}
        .stButton > button[kind="primary"]:hover:not(:disabled) {{
            background-color: #1d4ed8;
            border-color: #1d4ed8;
            color: #ffffff;
        }}
        .stButton > button:disabled {{
            opacity: 0.52;
        }}

        /* Tabs */
        button[data-baseweb="tab"] {{
            color: var(--sf-text-secondary) !important;
            font-weight: 600 !important;
            font-size: 0.84rem !important;
        }}
        button[data-baseweb="tab"][aria-selected="true"] {{
            color: var(--sf-text-primary) !important;
        }}

        /* Dataframes & Expanders */
        div[data-testid="stDataFrame"] {{
            border: 1px solid var(--sf-border);
            border-radius: 10px;
            overflow: hidden;
        }}
        details[data-testid="stExpander"] {{
            background-color: var(--sf-bg-surface);
            border: 1px solid var(--sf-border);
            border-radius: 10px;
            margin-bottom: 0.45rem;
        }}
        hr {{
            border-color: var(--sf-border) !important;
            margin: 1.15rem 0 !important;
        }}

        /* Section divider title */
        .sf-section-label {{
            font-size: 0.7rem;
            text-transform: uppercase;
            letter-spacing: 0.09em;
            color: var(--sf-text-muted);
            font-weight: 700;
            margin: 0.25rem 0 0.55rem 0;
        }}

        /* Desktop (1024px+): crisp fixed-proportion collapsible sidebar */
        @media (min-width: 1024px) {{
            section[data-testid="stSidebar"][aria-expanded="true"] {{
                min-width: 248px !important;
                max-width: 272px !important;
            }}
        }}

        /* Tablet responsiveness (768px–1023px) */
        @media (max-width: 1023px) {{
            .block-container {{
                padding-left: 1.1rem;
                padding-right: 1.1rem;
            }}
            section[data-testid="stSidebar"][aria-expanded="true"] {{
                min-width: 232px !important;
                max-width: 256px !important;
            }}
            .sf-pipeline-wrap {{
                grid-template-columns: repeat(3, minmax(0, 1fr));
            }}
            .sf-meta-grid {{
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }}
            .sf-meta-grid-3 {{
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }}
            .sf-kpi-value {{
                font-size: 1.38rem;
            }}
        }}

        /* Mobile responsiveness (320px–767px): compact slide-out drawer */
        @media (max-width: 767px) {{
            .block-container {{
                padding-top: 0.85rem;
                padding-left: 0.75rem;
                padding-right: 0.75rem;
                padding-bottom: 1.75rem;
                max-width: 100vw !important;
                overflow-x: hidden;
            }}
            section[data-testid="stSidebar"] {{
                width: min(82vw, 286px) !important;
                min-width: min(82vw, 260px) !important;
                max-width: 286px !important;
                box-shadow: 10px 0 32px rgba(0, 0, 0, 0.42);
                z-index: 999999 !important;
            }}
            section[data-testid="stSidebar"][aria-expanded="false"] {{
                box-shadow: none !important;
                width: 0 !important;
                min-width: 0 !important;
            }}
            section[data-testid="stSidebar"] > div:first-child {{
                padding: 0.55rem 0.62rem 0.7rem 0.62rem;
            }}
            section[data-testid="stSidebar"] div[role="radiogroup"] label {{
                min-height: 36px !important;
                padding: 0.34rem 0.55rem !important;
            }}
            section[data-testid="stSidebar"] div[role="radiogroup"] label p {{
                font-size: 0.8rem !important;
            }}
            .sf-page-title {{
                font-size: 1.2rem;
            }}
            .sf-page-subtitle {{
                font-size: 0.79rem;
            }}
            .sf-pipeline-wrap {{
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }}
            .sf-meta-grid,
            .sf-meta-grid-3,
            .sf-meta-grid-2 {{
                grid-template-columns: 1fr;
            }}
            .sf-kpi-card {{
                min-height: 88px;
                padding: 0.72rem 0.82rem;
            }}
            .sf-kpi-value {{
                font-size: 1.26rem;
            }}
            .sf-panel {{
                padding: 0.8rem 0.88rem;
            }}
            section[data-testid="stMain"] div[data-testid="stHorizontalBlock"] {{
                flex-wrap: wrap !important;
                gap: 0.5rem !important;
            }}
            section[data-testid="stMain"] div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {{
                min-width: min(100%, 240px) !important;
                flex: 1 1 240px !important;
            }}
            div[role="dialog"] {{
                width: 94vw !important;
                max-width: 94vw !important;
            }}
        }}

        @media (max-width: 480px) {{
            .sf-pipeline-wrap {{
                grid-template-columns: 1fr;
            }}
            section[data-testid="stMain"] div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {{
                min-width: 100% !important;
                flex: 1 1 100% !important;
            }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )
