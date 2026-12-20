"""Alert feed components, live scenario simulator, and n8n automation control panel."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.utils.api_client import FactoryAPIClient
from frontend.utils.formatting import (
    COLORS,
    escape_html,
    format_status_label,
    format_timestamp,
    get_status_color,
    render_badge,
)


def render_alert_feed(anomalies_df: pd.DataFrame, max_items: int = 5) -> None:
    """Display the latest warning/critical anomaly alerts."""
    if anomalies_df.empty:
        st.info("No anomaly reports recorded in the database yet.")
        return

    alerts = anomalies_df[anomalies_df["has_anomaly"]].head(max_items)
    if alerts.empty:
        st.success("All recorded readings are within normal operating limits.")
        return

    for _, row in alerts.iterrows():
        sev = str(row["status"])
        color = get_status_color(sev)
        badge = render_badge(sev)
        ts = format_timestamp(row["timestamp"])
        st.markdown(
            f"""
            <div class="sf-alert-row" style="--sev-color:{color};">
                <div class="sf-alert-title">
                    <span class="sf-mono">{escape_html(row['machine_id'])}</span>
                    {badge}
                </div>
                <div class="sf-alert-body">{escape_html(row['summary'])}</div>
                <div style="font-size:0.71rem;color:var(--sf-text-muted);margin-top:0.28rem;">
                    {escape_html(ts)} &nbsp;•&nbsp; <span class="sf-mono">{escape_html(row['report_id'])}</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_simulator_panel(
    api_client: FactoryAPIClient,
    default_machine_id: str = "CNC-MILL-01",
    key_prefix: str = "sim",
    title: str = "Interactive Scenario Simulator (POST /agents/run)",
    compact: bool = False,
    demo_mode: bool = False,
) -> None:
    """Render live simulation controls that trigger the FastAPI multi-agent pipeline."""
    st.markdown(
        f"""
        <div class="sf-panel-title" style="margin-top:0.1rem;">
            <span>🎛️ {escape_html(title)}</span>
            <span style="font-size:0.71rem;color:var(--sf-accent-cyan);font-weight:600;">{'Disabled in Public Demo Mode' if demo_mode else 'Simulated Telemetry Only'}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if demo_mode:
        st.caption(
            "Live pipeline execution (`POST /agents/run`) is disabled in **Public Demo Mode**. "
            "Browse the pre-loaded synthetic normal, warning, and critical examples across all pages."
        )

    if compact:
        col_m, col_s, col_b = st.columns([2, 1.4, 1.35])
    else:
        col_m, col_s, col_b = st.columns([2.2, 1.5, 1.3])

    with col_m:
        machine_id = st.text_input(
            "Machine ID",
            value=default_machine_id,
            key=f"{key_prefix}_machine_id",
            placeholder="CNC-MILL-01",
            disabled=demo_mode,
        ).strip() or "CNC-MILL-01"
    with col_s:
        scenario = st.selectbox(
            "Scenario",
            options=["normal", "warning", "critical"],
            format_func=lambda s: {"normal": "🟢 Normal", "warning": "🟡 Warning", "critical": "🔴 Critical"}[s],
            key=f"{key_prefix}_scenario",
            disabled=demo_mode,
        )
    with col_b:
        st.markdown("<div style='height:1.68rem'></div>", unsafe_allow_html=True)
        run_clicked = st.button(
            "▶ Run Pipeline",
            type="primary",
            width="stretch",
            disabled=demo_mode,
            key=f"{key_prefix}_run_btn",
        )

    if run_clicked and not demo_mode:
        with st.spinner(f"Running 4-agent pipeline for {machine_id} ({scenario})..."):
            result = api_client.run_agents(machine_id=machine_id, scenario=scenario)
        if not result.ok:
            st.error(f"Simulation failed: {result.error}")
            return
        st.session_state["last_simulation_result"] = result.data
        st.session_state[f"{key_prefix}_last_run"] = result.data
        st.rerun()

    last_run = st.session_state.get(f"{key_prefix}_last_run")
    if last_run:
        reading = last_run.get("reading", {})
        anomaly = last_run.get("anomaly_report", {})
        risk = last_run.get("risk_assessment", {})
        decision = last_run.get("decision", {})
        execution = last_run.get("execution", {})

        exec_status = execution.get("status", "unknown")
        border_col = get_status_color(exec_status)
        st.markdown(
            f"""
            <div class="sf-panel" style="border-left:3px solid {border_col};margin-top:0.55rem;margin-bottom:0.2rem;">
                <div class="sf-panel-title">
                    <span>Latest Run • <span class="sf-mono">{escape_html(reading.get('machine_id'))}</span> ({escape_html(str(reading.get('scenario')).upper())})</span>
                    {render_badge(exec_status)}
                </div>
                <div class="sf-meta-grid-3">
                    <div><div class="sf-meta-label">Telemetry</div><div class="sf-meta-value sf-mono">{escape_html(reading.get('temperature'))}°C • {escape_html(reading.get('vibration'))} mm/s • {escape_html(reading.get('rpm'))} RPM</div></div>
                    <div><div class="sf-meta-label">Anomaly &amp; Risk</div><div class="sf-meta-value">{escape_html(format_status_label(anomaly.get('status')))} • {escape_html(risk.get('risk_score'))}/100 ({escape_html(format_status_label(risk.get('risk_level')))})</div></div>
                    <div><div class="sf-meta-label">Action ID</div><div class="sf-meta-value sf-mono">{escape_html(decision.get('action_id'))}</div></div>
                </div>
                <div style="font-size:0.81rem;color:var(--sf-text-secondary);margin-top:0.5rem;">
                    <strong style="color:var(--sf-text-primary);">Decision:</strong> {escape_html(decision.get('recommended_action'))}
                    &nbsp;|&nbsp; <strong style="color:var(--sf-text-primary);">Executed:</strong> {escape_html(execution.get('executed'))}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if execution.get("status") == "pending_approval":
            st.warning(
                "Critical action is held in `pending_approval` and was NOT executed. "
                "Open **Human Approval** in the sidebar to approve or reject it."
            )


def render_n8n_automation_panel(
    api_client: FactoryAPIClient,
    default_machine_id: str = "CNC-MILL-01",
    key_prefix: str = "n8n_auto",
    demo_mode: bool = False,
) -> None:
    """Render the n8n workflow automation control panel inside the existing dashboard.

    Never stores or displays webhook URLs, tokens, or credentials in frontend code.
    All triggers flow strictly through FastAPI (POST /workflow/trigger).
    """
    if demo_mode:
        st.markdown(
            f"""
            <div class="sf-panel-title" style="margin-top:0.1rem;">
                <span>🔁 n8n Workflow Automation — Smart Factory Agentic AI Orchestration</span>
                <span class="sf-header-actions">
                    {render_badge("disabled", "n8n: Unavailable (Demo Mode)")}
                    {render_badge("warning", "DEMO MODE")}
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.info(
            "n8n workflow orchestration and Slack notifications are **unavailable in Public Demo Mode**. "
            "No webhooks or external automation triggers are called from this public deployment."
        )
        c_m, c_s, c_b = st.columns([2.2, 1.5, 1.4])
        with c_m:
            st.text_input(
                "Target Machine ID",
                value=default_machine_id,
                key=f"{key_prefix}_machine_id",
                disabled=True,
            )
        with c_s:
            st.selectbox(
                "Automation Scenario",
                options=["normal", "warning", "critical"],
                key=f"{key_prefix}_scenario",
                disabled=True,
            )
        with c_b:
            st.markdown("<div style='height:1.68rem'></div>", unsafe_allow_html=True)
            st.button(
                "⚡ Run Automation",
                type="primary",
                disabled=True,
                width="stretch",
                key=f"{key_prefix}_trigger_btn",
            )
        return

    status_res = api_client.get_workflow_status()
    if status_res.ok and isinstance(status_res.data, dict):
        wf_state = status_res.data
        automation_status = str(wf_state.get("automation_status") or "unknown")
        n8n_reachable = bool(wf_state.get("n8n_reachable"))
        webhook_configured = bool(wf_state.get("webhook_configured"))
        latest_from_api = wf_state.get("latest_trigger")
        pending_waits = int(wf_state.get("pending_waits") or 0)
    else:
        automation_status = "offline"
        n8n_reachable = False
        webhook_configured = False
        latest_from_api = None
        pending_waits = 0

    st.markdown(
        f"""
        <div class="sf-panel-title" style="margin-top:0.1rem;">
            <span>🔁 n8n Workflow Automation — Smart Factory Agentic AI Orchestration</span>
            <span class="sf-header-actions">
                {render_badge("online" if n8n_reachable else "offline", "n8n: Connected" if n8n_reachable else "n8n: Unreachable")}
                {render_badge("waiting_for_approval" if pending_waits > 0 else "normal", f"Wait Nodes: {pending_waits}")}
                {render_badge(automation_status)}
            </span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not status_res.ok:
        st.warning(f"FastAPI workflow status endpoint unavailable: {status_res.error}")
    elif not webhook_configured:
        st.info(
            "Backend `N8N_WEBHOOK_URL` is not configured yet. Add your active n8n production "
            "webhook URL to the server `.env` file and restart FastAPI to enable automation triggers."
        )
    elif not n8n_reachable:
        st.warning(
            "n8n Community Edition appears unreachable on its health endpoint. "
            "Start the n8n Docker container and verify the workflow is Active."
        )

    c_m, c_s, c_b = st.columns([2.2, 1.5, 1.4])
    with c_m:
        machine_id = (
            st.text_input(
                "Target Machine ID",
                value=default_machine_id,
                key=f"{key_prefix}_machine_id",
                placeholder="CNC-MILL-01",
            ).strip()
            or "CNC-MILL-01"
        )
    with c_s:
        scenario = st.selectbox(
            "Automation Scenario",
            options=["normal", "warning", "critical"],
            format_func=lambda s: {
                "normal": "🟢 Normal",
                "warning": "🟡 Warning",
                "critical": "🔴 Critical",
            }[s],
            key=f"{key_prefix}_scenario",
        )
    with c_b:
        st.markdown("<div style='height:1.68rem'></div>", unsafe_allow_html=True)
        trigger_clicked = st.button(
            "⚡ Run Automation",
            type="primary",
            disabled=not (status_res.ok and webhook_configured),
            width="stretch",
            key=f"{key_prefix}_trigger_btn",
        )

    if trigger_clicked:
        with st.spinner(f"Submitting '{scenario}' scenario for {machine_id} to n8n..."):
            res = api_client.trigger_workflow(machine_id=machine_id, scenario=scenario)
        if not res.ok:
            st.session_state[f"{key_prefix}_error"] = (
                f"HTTP {res.status_code or 'unreachable'}: {res.error}"
            )
            st.session_state.pop(f"{key_prefix}_last_result", None)
        else:
            st.session_state[f"{key_prefix}_last_result"] = res.data
            st.session_state.pop(f"{key_prefix}_error", None)
        st.rerun()

    last_error = st.session_state.get(f"{key_prefix}_error")
    if last_error:
        st.error(f"Automation trigger failed: {last_error}")

    result = st.session_state.get(f"{key_prefix}_last_result") or latest_from_api
    if isinstance(result, dict):
        wf_status = str(result.get("workflow_status") or "submitted")
        border_col = get_status_color(wf_status)
        ts = format_timestamp(result.get("timestamp"))
        done_ts = format_timestamp(result.get("completed_at")) if result.get("completed_at") else "In progress / awaiting review"

        temp = result.get("temperature")
        vib = result.get("vibration")
        rpm = result.get("rpm")
        telemetry_txt = (
            f"{temp:.2f} °C • {vib:.2f} mm/s • {rpm:.1f} RPM"
            if (temp is not None and vib is not None and rpm is not None)
            else "Awaiting n8n execution output"
        )
        risk_val = result.get("risk_score")
        risk_txt = (
            f"{float(risk_val):.2f}/100 ({format_status_label(result.get('risk_level'))})"
            if risk_val is not None
            else "—"
        )
        req_app = result.get("requires_approval")
        approval_txt = "Required (Mandatory)" if req_app is True else ("Not Required" if req_app is False else "—")
        ai_stat = result.get("ai_status")
        ai_txt = format_status_label(ai_stat) if ai_stat else "—"

        st.markdown(
            f"""
            <div class="sf-panel" style="border-left:3px solid {border_col};margin-top:0.6rem;margin-bottom:0.2rem;">
                <div class="sf-panel-title">
                    <span>
                        Latest Trigger • <span class="sf-mono">{escape_html(result.get('trigger_id'))}</span>
                        &nbsp;({escape_html(result.get('machine_id'))} / {escape_html(str(result.get('scenario')).upper())})
                    </span>
                    {render_badge(wf_status)}
                </div>
                <div style="font-size:0.82rem;color:var(--sf-text-primary);margin-bottom:0.55rem;">
                    {escape_html(result.get('message'))}
                </div>
                <div class="sf-meta-grid-3">
                    <div><div class="sf-meta-label">Telemetry</div><div class="sf-meta-value sf-mono">{escape_html(telemetry_txt)}</div></div>
                    <div><div class="sf-meta-label">Anomaly Status</div><div class="sf-meta-value">{escape_html(format_status_label(result.get('anomaly_status')) if result.get('anomaly_status') else '—')}</div></div>
                    <div><div class="sf-meta-label">Risk Score (Rule-Based)</div><div class="sf-meta-value sf-mono">{escape_html(risk_txt)}</div></div>
                    <div><div class="sf-meta-label">Decision Type</div><div class="sf-meta-value">{escape_html(format_status_label(result.get('decision_type')) if result.get('decision_type') else '—')}</div></div>
                    <div><div class="sf-meta-label">Execution Status</div><div class="sf-meta-value">{escape_html(format_status_label(result.get('execution_status')) if result.get('execution_status') else '—')}</div></div>
                    <div><div class="sf-meta-label">Human Approval</div><div class="sf-meta-value">{escape_html(approval_txt)}</div></div>
                    <div><div class="sf-meta-label">NVIDIA Advisory</div><div class="sf-meta-value">{escape_html(ai_txt)}</div></div>
                    <div><div class="sf-meta-label">Submitted (UTC)</div><div class="sf-meta-value sf-mono">{escape_html(ts)}</div></div>
                    <div><div class="sf-meta-label">Completed (UTC)</div><div class="sf-meta-value sf-mono">{escape_html(done_ts)}</div></div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if result.get("error_summary"):
            st.error(f"Workflow Error: {result['error_summary']}")
        if wf_status == "pending_approval":
            st.warning(
                "Critical action is awaiting explicit human approval. Open **Human Approval** "
                "in the sidebar once Wait registration completes."
            )
