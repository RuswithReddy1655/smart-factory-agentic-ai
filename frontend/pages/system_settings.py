"""System Settings & Diagnostics page (zero secrets exposed)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from backend.config import (
    APP_VERSION,
    RPM_THRESHOLDS,
    TEMPERATURE_THRESHOLDS,
    VIBRATION_THRESHOLDS,
)
from frontend.components.metric_cards import render_kpi_card, render_page_header
from frontend.utils.api_client import DEFAULT_API_BASE_URL, FactoryAPIClient
from frontend.utils.database import DatabaseSnapshot, compute_ai_insight_metrics
from frontend.utils.formatting import COLORS, escape_html, render_badge


def render(
    snapshot: DatabaseSnapshot,
    api_client: FactoryAPIClient,
    health_data: dict | None,
    backend_online: bool,
    raw_snapshot: DatabaseSnapshot | None = None,
    demo_mode: bool | None = None,
) -> None:
    """Render live backend/database/AI/n8n/Slack diagnostics without exposing any secrets."""
    if demo_mode is None:
        from frontend.utils.demo_data import is_demo_mode

        demo_mode = is_demo_mode()
    right_badges = render_badge("normal", "Secrets Redacted")
    render_page_header(
        title="System Settings",
        subtitle="Service connectivity, operating thresholds, and platform integration status.",
        eyebrow="CONFIGURATION & HEALTH",
        right_html=right_badges,
    )
    physical = raw_snapshot or snapshot

    if demo_mode:
        wf_data: dict = {}
        n8n_reachable = False
        webhook_configured = False
        pending_waits = 0
        nvidia_state = "DISABLED"
        nvidia_color = COLORS["warning"]
        ai_metrics: dict = {"successful_count": 0, "failed_count": 0}
    else:
        # Live read-only workflow status (safe server projection — no webhook URLs or tokens)
        wf_res = api_client.get_workflow_status() if backend_online else None
        wf_data = wf_res.data if (wf_res and wf_res.ok and isinstance(wf_res.data, dict)) else {}
        n8n_reachable = bool(wf_data.get("n8n_reachable"))
        webhook_configured = bool(wf_data.get("webhook_configured"))
        pending_waits = int(wf_data.get("pending_waits") or 0)

        ai_metrics = compute_ai_insight_metrics(snapshot.ai_insights) if snapshot.connected else {}
        nvidia_state = "CONNECTED" if ai_metrics.get("latest_available") else "DISABLED"
        nvidia_color = COLORS["normal"] if nvidia_state == "CONNECTED" else COLORS["warning"]

    k1, k2, k3, k4, k5 = st.columns(5)
    with k1:
        render_kpi_card(
            "FastAPI Backend",
            "DISABLED" if demo_mode else ("ONLINE" if backend_online else "OFFLINE"),
            "Local Integration Disabled" if demo_mode else (health_data.get("version", APP_VERSION) if health_data else api_client.base_url),
            COLORS["warning"] if demo_mode else (COLORS["normal"] if backend_online else COLORS["critical"]),
            "🔌",
        )
    with k2:
        render_kpi_card(
            "Database",
            "NOT CONNECTED" if demo_mode else ("CONNECTED" if snapshot.connected else "OFFLINE"),
            "Sample Dataset" if demo_mode else (f"{len(physical.tables_found)} tables (read-only)" if physical.connected else "Database unavailable"),
            COLORS["accent_cyan"] if demo_mode else (COLORS["normal"] if snapshot.connected else COLORS["critical"]),
            "🗄️",
        )
    with k3:
        render_kpi_card(
            "NVIDIA AI",
            "DISABLED" if demo_mode else nvidia_state,
            "Local Integration Disabled" if demo_mode else f"{ai_metrics.get('successful_count', 0)} success / {ai_metrics.get('failed_count', 0)} fail",
            COLORS["warning"] if demo_mode else nvidia_color,
            "✨",
        )
    with k4:
        render_kpi_card(
            "n8n Workflow",
            "DISABLED" if demo_mode else ("CONNECTED" if n8n_reachable else "DISCONNECTED"),
            "Local Integration Disabled" if demo_mode else f"Webhook cfg: {'Yes' if webhook_configured else 'No'} • Waits: {pending_waits}",
            COLORS["warning"] if demo_mode else (COLORS["normal"] if n8n_reachable else COLORS["warning"]),
            "🔁",
        )
    with k5:
        render_kpi_card(
            "Slack Alerts",
            "DISABLED" if demo_mode else "EXTERNAL",
            "Local Integration Disabled" if demo_mode else "Managed in n8n (not polled)",
            COLORS["warning"] if demo_mode else COLORS["text_muted"],
            "💬",
        )

    st.markdown("<div style='height:0.65rem'></div>", unsafe_allow_html=True)

    c1, c2 = st.columns([1.15, 1.0])
    with c1:
        with st.container(border=True):
            st.markdown("#### Backend Connection Settings")
            if demo_mode:
                st.caption(
                    "Backend endpoint settings, live health checks, local SQLite paths, and private integrations are disabled."
                )
            elif not backend_online:
                st.warning(
                    f"FastAPI backend at `{api_client.base_url}` is currently unreachable. "
                    "Read-only SQLite history remains available. Start Uvicorn locally to enable simulations and approvals:\n\n"
                    "`uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000`"
                )
            new_url = st.text_input(
                "FastAPI Base URL (session setting)",
                value="Local Integration Disabled" if demo_mode else st.session_state.get("api_base_url", DEFAULT_API_BASE_URL),
                key="settings_api_url_input",
                disabled=demo_mode,
            ).strip() or DEFAULT_API_BASE_URL

            b1, b2 = st.columns(2)
            with b1:
                if st.button("Apply & Test Connection", type="primary", width="stretch", key="settings_apply_url", disabled=demo_mode) and not demo_mode:
                    st.session_state["api_base_url"] = new_url
                    st.session_state["_force_health_refresh"] = True
                    test_res = FactoryAPIClient(base_url=new_url).health()
                    if test_res.ok:
                        st.success(f"Connected to {new_url} — {test_res.data}")
                    else:
                        st.error(f"Connection failed: {test_res.error}")
            with b2:
                if st.button("Reset to Default", width="stretch", key="settings_reset_url", disabled=demo_mode) and not demo_mode:
                    st.session_state["api_base_url"] = DEFAULT_API_BASE_URL
                    st.rerun()

            if demo_mode:
                st.markdown("**Data Source:** Sample Dataset (live database not connected).")
            else:
                st.markdown(f"**SQLite Database Path (read-only):** `{snapshot.db_path}`")
            if (not demo_mode) and health_data:
                with st.expander("Advanced Diagnostics — Live Health & Latest Approval Response"):
                    st.markdown("**GET /health**")
                    st.json(health_data)
                    last_app_resp = st.session_state.get("last_approval_api_response")
                    if last_app_resp:
                        st.markdown("**Latest Approval / Rejection API Response**")
                        st.json(last_app_resp)

        # Safe workflow metadata (zero URLs or tokens)
        workflow_active_raw = str(wf_data.get("workflow_active") or "unverified")
        health_detail = wf_data.get("health_detail")
        wf_active_labels = {
            "active": "Active (Verified)",
            "inactive": "Inactive (Webhook 404)",
            "unverified": "Unverified (n8n Offline)",
            "reachable_unverified": "Reachable (Not Triggered Yet)",
            "not_configured": "Not Configured",
        }
        wf_active_txt = (
            "Local Integration Disabled"
            if demo_mode
            else wf_active_labels.get(workflow_active_raw, "Unverified")
        )
        wf_panel_badge = (
            render_badge("disabled", "Local Integration Disabled")
            if demo_mode
            else render_badge(
                "online" if n8n_reachable else "offline",
                "n8n Reachable" if n8n_reachable else "n8n Unreachable",
            )
        )
        st.markdown(
            "".join(
                [
                    '<div class="sf-panel">',
                    '<div class="sf-panel-title">',
                    '<span>Workflow &amp; Integration Status (Redacted View)</span>',
                    f'{wf_panel_badge}',
                    '</div>',
                    '<div class="sf-meta-grid-2">',
                    f'<div><div class="sf-meta-label">Webhook Configured</div><div class="sf-meta-value">{"Local Integration Disabled" if demo_mode else ("Yes (server .env)" if webhook_configured else "No")}</div></div>',
                    f'<div><div class="sf-meta-label">n8n Service Reachable</div><div class="sf-meta-value">{"Local Integration Disabled" if demo_mode else ("Reachable" if n8n_reachable else "Unreachable")}</div></div>',
                    f'<div><div class="sf-meta-label">Workflow Active</div><div class="sf-meta-value">{escape_html(wf_active_txt)}</div></div>',
                    f'<div><div class="sf-meta-label">Pending Wait Nodes</div><div class="sf-meta-value sf-mono">{"—" if demo_mode else pending_waits}</div></div>',
                    f'<div><div class="sf-meta-label">Slack Integration Monitoring</div><div class="sf-meta-value">{"Local Integration Disabled" if demo_mode else "External n8n node (not directly polled)"}</div></div>',
                    f'<div><div class="sf-meta-label">Total DB Rows</div><div class="sf-meta-value sf-mono">{sum(physical.table_counts.values()) if physical.connected else 0}{" (sample)" if demo_mode else f" ({snapshot.total_excluded_records} excluded)"}</div></div>',
                    '</div>',
                    '</div>',
                ]
            ),
            unsafe_allow_html=True,
        )
        if (not demo_mode) and backend_online and (not n8n_reachable) and health_detail:
            st.warning(f"n8n Connectivity Diagnostic: {health_detail}")

    with c2:
        st.markdown("#### Sample Dataset Row Counts" if demo_mode else "#### SQLite Table Row Counts (Raw vs. Validated)")
        if physical.connected:
            rows = [
                {
                    "Dataset" if demo_mode else "Table": name,
                    "Sample Rows" if demo_mode else "Raw SQLite Rows": physical.table_counts[name],
                    "Valid Rows" if demo_mode else "Valid Operational Rows": snapshot.table_counts[name],
                    "Excluded Invalid": snapshot.excluded_record_counts.get(name, 0),
                }
                for name in physical.table_counts
            ]
            st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
            if snapshot.excluded_machine_ids:
                st.caption(
                    f"Excluded invalid machine ID(s): {', '.join(snapshot.excluded_machine_ids)}. "
                    "Records remain untouched in SQLite."
                )
        else:
            st.error(f"Cannot inspect SQLite tables: {physical.error}")

    st.markdown("#### Active Sensor Operating Thresholds")
    thresh_df = pd.DataFrame(
        [
            {
                "Metric": "Temperature",
                "Unit": TEMPERATURE_THRESHOLDS.unit,
                "Normal Range": f"{TEMPERATURE_THRESHOLDS.normal_min} – {TEMPERATURE_THRESHOLDS.normal_max}",
                "Warning Range": f"{TEMPERATURE_THRESHOLDS.warning_min}–{TEMPERATURE_THRESHOLDS.normal_min} or {TEMPERATURE_THRESHOLDS.normal_max}–{TEMPERATURE_THRESHOLDS.warning_max}",
                "Critical Condition": f"< {TEMPERATURE_THRESHOLDS.warning_min} or > {TEMPERATURE_THRESHOLDS.warning_max}",
            },
            {
                "Metric": "Vibration",
                "Unit": VIBRATION_THRESHOLDS.unit,
                "Normal Range": f"{VIBRATION_THRESHOLDS.normal_min} – {VIBRATION_THRESHOLDS.normal_max}",
                "Warning Range": f"{VIBRATION_THRESHOLDS.normal_max} – {VIBRATION_THRESHOLDS.warning_max}",
                "Critical Condition": f"> {VIBRATION_THRESHOLDS.warning_max}",
            },
            {
                "Metric": "RPM",
                "Unit": RPM_THRESHOLDS.unit,
                "Normal Range": f"{RPM_THRESHOLDS.normal_min} – {RPM_THRESHOLDS.normal_max}",
                "Warning Range": f"{RPM_THRESHOLDS.warning_min}–{RPM_THRESHOLDS.normal_min} or {RPM_THRESHOLDS.normal_max}–{RPM_THRESHOLDS.warning_max}",
                "Critical Condition": f"< {RPM_THRESHOLDS.warning_min} or > {RPM_THRESHOLDS.warning_max}",
            },
        ]
    )
    st.dataframe(thresh_df, width="stretch", hide_index=True)

    st.markdown("#### Architecture & Integration Status")
    matrix_df = pd.DataFrame(
        [
            {
                "Component": "FastAPI REST Backend",
                "Status": "Local Integration Disabled" if demo_mode else "Implemented & Active",
                "Cost": "Free / OSS",
                "Notes": (
                    "Local backend service not connected in this environment"
                    if demo_mode
                    else "11 endpoints on 127.0.0.1:8000 (incl. /ai-insights & /workflow/*)"
                ),
            },
            {
                "Component": "SQLite Persistence",
                "Status": "Sample Dataset" if demo_mode else "Implemented & Active",
                "Cost": "Free / Built-in",
                "Notes": (
                    "Sample factory dataset; local database not connected"
                    if demo_mode
                    else "8 tables incl. ai_insights & workflow_approvals in smart_factory.db"
                ),
            },
            {"Component": "4 Factory Python Agents", "Status": "Sample Records" if demo_mode else "Implemented & Active", "Cost": "Free / OSS", "Notes": "Monitoring, Predictive, Decision, Orchestration"},
            {"Component": "n8n Community Approval Flow", "Status": "Local Integration Disabled" if demo_mode else "Implemented (Docker)", "Cost": "Free / OSS", "Notes": "Local integration disabled" if demo_mode else "Wait registration + human approval callback sync"},
            {"Component": "Slack Notifications", "Status": "Local Integration Disabled" if demo_mode else "External (n8n)", "Cost": "External", "Notes": "Local integration disabled" if demo_mode else "Not integrated directly in FastAPI/Streamlit codebase; status not polled"},
            {"Component": "Streamlit Control Room UI", "Status": "Online" if demo_mode else "Implemented & Active", "Cost": "Free / OSS", "Notes": "8 responsive pages, dark/light theme, Plotly visuals"},
            {"Component": "2D Schematic Digital Twin", "Status": "Sample Dataset" if demo_mode else "Implemented (Simulated)", "Cost": "Free / OSS", "Notes": "2D factory floor map + CNC schematic"},
            {"Component": "NVIDIA Nemotron Advisory", "Status": "Local Integration Disabled" if demo_mode else "Implemented & Active (Advisory)", "Cost": "NVIDIA Build API", "Notes": "Sample advisory records only" if demo_mode else "nvidia/nemotron-3.5-super-vl-120b-a12b; never overrides rules"},
            {"Component": "NVIDIA NeMo Guardrails", "Status": "Planned (Not Active)", "Cost": "Free / OSS", "Notes": "Future safety policy guardrails"},
            {"Component": "NVIDIA Omniverse / OpenUSD", "Status": "Planned (Not Active)", "Cost": "Hardware dependent", "Notes": "Future 3D Digital Twin live sync"},
        ]
    )
    st.dataframe(matrix_df, width="stretch", hide_index=True)

    st.markdown(
        "".join(
            [
                '<div class="sf-panel" style="margin-top:0.5rem;">',
                f'<div class="sf-panel-title"><span>Security &amp; Safety Governance</span>{render_badge("normal", "Read-Only Safeguards")}</div>',
                '<div style="font-size:0.82rem;color:var(--sf-text-secondary);line-height:1.55;">',
                (
                    '• Sample factory data is used in this environment. Live integrations and machine execution are not connected.<br>'
                    if demo_mode
                    else ''
                ),
                '• API keys, webhook URLs, bearer tokens, and Wait resume URLs are <strong>never exposed</strong> in the UI.<br>',
                '• Dashboard reads database records in <strong>strict read-only mode</strong>; all state changes require validated backend calls.<br>',
                '• All machine actions are <strong>simulated</strong> — no real industrial hardware is connected.',
                '</div></div>',
            ]
        ),
        unsafe_allow_html=True,
    )
