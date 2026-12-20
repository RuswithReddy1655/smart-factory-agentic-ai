"""Agent Intelligence page showing the 4-agent orchestration pipeline and live runs."""

from __future__ import annotations

import streamlit as st

from frontend.components.alerts import (
    render_n8n_automation_panel,
    render_simulator_panel,
)
from frontend.components.metric_cards import (
    render_empty_state,
    render_kpi_card,
    render_page_header,
)
from frontend.utils.api_client import FactoryAPIClient
from frontend.utils.database import DatabaseSnapshot, compute_ai_insight_metrics
from frontend.utils.formatting import (
    COLORS,
    escape_html,
    format_status_label,
    format_timestamp,
    get_status_color,
    render_badge,
)

ADVISORY_DISCLAIMER = (
    "AI-generated recommendations are advisory only and do not directly control machine execution."
)


def _agent_card(
    name: str,
    role: str,
    status: str,
    machine_id: str,
    timestamp: str,
    summary: str,
    accent: str,
    module_path: str,
) -> None:
    st.markdown(
        f"""
        <div class="sf-panel" style="border-top:3px solid {accent};height:100%;">
            <div class="sf-panel-title">
                <span>{escape_html(name)}</span>
                {render_badge(status)}
            </div>
            <div style="font-size:0.75rem;color:var(--sf-accent-cyan);font-weight:600;margin-bottom:0.42rem;">
                {escape_html(role)}
            </div>
            <div style="font-size:0.83rem;color:var(--sf-text-primary);line-height:1.45;margin-bottom:0.55rem;">
                {escape_html(summary)}
            </div>
            <div style="font-size:0.71rem;color:var(--sf-text-muted);border-top:1px solid var(--sf-border);padding-top:0.42rem;line-height:1.55;">
                Machine: <span class="sf-mono">{escape_html(machine_id)}</span> &nbsp;•&nbsp;
                Last run: {escape_html(timestamp)}<br>
                Module: <span class="sf-mono">{escape_html(module_path)}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render(
    snapshot: DatabaseSnapshot,
    api_client: FactoryAPIClient,
    demo_mode: bool = False,
) -> None:
    """Visualize the multi-agent orchestration pipeline and live execution summaries."""
    badges = render_badge("normal", "4 Deterministic Agents Active")
    if demo_mode:
        badges = f'{render_badge("warning", "DEMO MODE")}{badges}'
    render_page_header(
        title="Agent Intelligence & Orchestration",
        subtitle=(
            "Sample four-agent pipeline results. NVIDIA Nemotron API and n8n automation are disabled in Public Demo Mode."
            if demo_mode
            else "Deterministic multi-agent execution flow clearly separated from advisory NVIDIA Nemotron AI insights."
        ),
        eyebrow="MULTI-AGENT PIPELINE",
        right_html=badges,
    )

    latest_rdg = snapshot.sensor_readings.iloc[0] if not snapshot.sensor_readings.empty else None
    latest_anm = snapshot.anomaly_reports.iloc[0] if not snapshot.anomaly_reports.empty else None
    latest_rsk = snapshot.risk_assessments.iloc[0] if not snapshot.risk_assessments.empty else None
    latest_dec = snapshot.decisions.iloc[0] if not snapshot.decisions.empty else None
    latest_exe = snapshot.executions.iloc[0] if not snapshot.executions.empty else None

    nodes = [
        ("STEP 1", "Sensor Data", "Telemetry Input", COLORS["accent_cyan"],
         f"{float(latest_rdg['temperature']):.1f}°C • {float(latest_rdg['vibration']):.2f} mm/s" if latest_rdg is not None else "No data"),
        ("STEP 2", "Monitoring", "Anomaly Detection", COLORS["normal"] if latest_anm is None else get_status_color(str(latest_anm["status"])),
         format_status_label(str(latest_anm["status"])) if latest_anm is not None else "Idle"),
        ("STEP 3", "Predictive", "Risk Score (0–100)", COLORS["warning"] if latest_rsk is None else get_status_color(str(latest_rsk["risk_level"])),
         f"{float(latest_rsk['risk_score']):.1f}/100" if latest_rsk is not None else "Idle"),
        ("STEP 4", "Decision", "Business Rules", COLORS["accent_blue"],
         format_status_label(str(latest_dec["decision_type"])) if latest_dec is not None else "Idle"),
        ("STEP 5", "Orchestration", "Safety Coordinator", COLORS["accent_cyan"],
         "Approval Gate Active" if (latest_dec is not None and bool(latest_dec["requires_approval"])) else "Auto-Safe"),
        ("STEP 6", "Execution", "Human / Simulated", COLORS["pending"] if latest_exe is None else get_status_color(str(latest_exe["status"])),
         format_status_label(str(latest_exe["status"])) if latest_exe is not None else "Idle"),
    ]

    html_parts = ['<div class="sf-pipeline-wrap">']
    for step_lbl, title, sub, col, stat in nodes:
        html_parts.append(
            f'<div class="sf-pipe-node" style="--node-color:{col};">'
            f'<div class="sf-pipe-step">{escape_html(step_lbl)}</div>'
            f'<div style="font-size:0.84rem;font-weight:700;color:var(--sf-text-primary);">{escape_html(title)}</div>'
            f'<div style="font-size:0.7rem;color:var(--sf-text-muted);margin-top:0.1rem;">{escape_html(sub)}</div>'
            f'<div class="sf-mono" style="font-size:0.74rem;color:{col};font-weight:650;margin-top:0.45rem;">{escape_html(stat)}</div>'
            f'</div>'
        )
    html_parts.append("</div>")
    st.markdown("".join(html_parts), unsafe_allow_html=True)

    st.markdown("<div style='height:0.55rem'></div>", unsafe_allow_html=True)

    st.markdown("#### Deterministic Core Agents (Authoritative Decisions)")
    r1c1, r1c2 = st.columns(2)
    with r1c1:
        _agent_card(
            name="1. Monitoring Agent",
            role="Abnormal Sensor Detection",
            status=str(latest_anm["status"]) if latest_anm is not None else "unknown",
            machine_id=str(latest_anm["machine_id"]) if latest_anm is not None else "—",
            timestamp=format_timestamp(latest_anm["timestamp"]) if latest_anm is not None else "Never",
            summary=str(latest_anm["summary"]) if latest_anm is not None else "Awaiting first telemetry run.",
            accent=COLORS["normal"] if latest_anm is None else get_status_color(str(latest_anm["status"])),
            module_path="backend/agents/monitoring_agent.py",
        )
    with r1c2:
        _agent_card(
            name="2. Predictive Intelligence Agent",
            role="Transparent Rule-Based Failure Risk",
            status=str(latest_rsk["risk_level"]) if latest_rsk is not None else "unknown",
            machine_id=str(latest_rsk["machine_id"]) if latest_rsk is not None else "—",
            timestamp=format_timestamp(latest_rsk["timestamp"]) if latest_rsk is not None else "Never",
            summary=str(latest_rsk["summary"]) if latest_rsk is not None else "Awaiting first risk assessment.",
            accent=COLORS["warning"] if latest_rsk is None else get_status_color(str(latest_rsk["risk_level"])),
            module_path="backend/agents/predictive_agent.py",
        )

    r2c1, r2c2 = st.columns(2)
    with r2c1:
        _agent_card(
            name="3. Decision-Making Agent",
            role="Factory Business Rules & Approval Policy",
            status=str(latest_dec["priority"]) if latest_dec is not None else "unknown",
            machine_id=str(latest_dec["machine_id"]) if latest_dec is not None else "—",
            timestamp=format_timestamp(latest_dec["timestamp"]) if latest_dec is not None else "Never",
            summary=str(latest_dec["rationale"]) if latest_dec is not None else "Awaiting first rule evaluation.",
            accent=COLORS["accent_blue"],
            module_path="backend/agents/decision_agent.py",
        )
    with r2c2:
        _agent_card(
            name="4. Execution & Orchestration Agent",
            role="Pipeline Coordination & Human Safety Gate",
            status=str(latest_exe["status"]) if latest_exe is not None else "unknown",
            machine_id=str(latest_exe["machine_id"]) if latest_exe is not None else "—",
            timestamp=format_timestamp(latest_exe["created_at"]) if latest_exe is not None else "Never",
            summary=str(latest_exe["message"]) if latest_exe is not None else "Awaiting first orchestration run.",
            accent=COLORS["accent_cyan"],
            module_path="backend/agents/orchestration_agent.py",
        )

    st.markdown("---")

    # n8n automation + Direct simulator inside crisp native bordered containers
    with st.container(border=True):
        render_n8n_automation_panel(
            api_client=api_client,
            default_machine_id="CNC-MILL-01",
            key_prefix="agents_n8n",
            demo_mode=demo_mode,
        )

    with st.container(border=True):
        render_simulator_panel(
            api_client=api_client,
            default_machine_id="CNC-MILL-01",
            key_prefix="agents_sim",
            title="Direct Pipeline Simulator (POST /agents/run)",
            demo_mode=demo_mode,
        )
        if st.session_state.get("agents_sim_last_run"):
            with st.expander("View Raw JSON Response from POST /agents/run"):
                st.json(st.session_state["agents_sim_last_run"])

    # NVIDIA Nemotron Advisory AI Section (clearly distinct from deterministic agents)
    st.markdown("---")
    st.markdown("#### AI Advisory – NVIDIA Nemotron (Service Metrics & History)")
    st.caption(ADVISORY_DISCLAIMER)

    ai_df = snapshot.ai_insights
    ai_metrics = compute_ai_insight_metrics(ai_df)

    avail_label = (
        "UNAVAILABLE (DEMO)"
        if demo_mode
        else ("AVAILABLE" if ai_metrics["latest_available"] else ("NO DATA" if ai_df.empty else "FALLBACK"))
    )
    avail_color = (
        COLORS["warning"]
        if demo_mode
        else (
            COLORS["normal"]
            if ai_metrics["latest_available"]
            else (COLORS["text_muted"] if ai_df.empty else COLORS["warning"])
        )
    )
    if demo_mode:
        st.info(
            "NVIDIA Nemotron live API calls are **unavailable in Public Demo Mode**. "
            "Entries below are static synthetic sample advisory records."
        )
    latency_display = (
        f"{ai_metrics['avg_latency_ms']:.1f} ms"
        if ai_metrics["avg_latency_ms"] is not None
        else "—"
    )

    m1, m2, m3 = st.columns(3)
    with m1:
        render_kpi_card("NVIDIA Status", avail_label, "Latest persisted state", avail_color, "✨")
    with m2:
        render_kpi_card("AI Success / Failed", f"{ai_metrics['successful_count']} / {ai_metrics['failed_count']}", f"{ai_metrics['skipped_count']} skipped (normal)", COLORS["normal"] if ai_metrics["failed_count"] == 0 else COLORS["warning"], "✅")
    with m3:
        render_kpi_card("Total Requests", ai_metrics["total_requests"], f"Avg latency: {latency_display} • {ai_metrics['total_tokens']} tokens", COLORS["accent_cyan"], "📡")

    st.markdown("<div style='height:0.55rem'></div>", unsafe_allow_html=True)

    if ai_df.empty:
        render_empty_state(
            "No historical AI insights saved yet",
            "Run a warning or critical simulation above (or pass include_ai_insights=true) to "
            "persist NVIDIA Nemotron insights in SQLite table `ai_insights`.",
        )
    else:
        fc1, fc2 = st.columns(2)
        with fc1:
            ai_machines = ["All Machines"] + sorted(ai_df["machine_id"].dropna().unique().tolist())
            sel_machine = st.selectbox("Filter AI Insights by Machine", options=ai_machines, key="ai_hist_machine")
        with fc2:
            ai_statuses = ["All Statuses"] + sorted(ai_df["status"].dropna().unique().tolist())
            sel_status = st.selectbox(
                "Filter AI Insights by Status",
                options=ai_statuses,
                format_func=lambda s: s if s == "All Statuses" else format_status_label(s),
                key="ai_hist_status",
            )

        filtered_ai = ai_df.copy()
        if sel_machine != "All Machines":
            filtered_ai = filtered_ai[filtered_ai["machine_id"] == sel_machine]
        if sel_status != "All Statuses":
            filtered_ai = filtered_ai[filtered_ai["status"] == sel_status]

        if filtered_ai.empty:
            st.info("No AI insights match the selected filters.")
        else:
            for _, row in filtered_ai.head(20).iterrows():
                st_label = format_status_label(str(row["status"]))
                ts_label = format_timestamp(row["created_at"])
                header = f"{row['insight_id']}  •  {row['machine_id']}  •  {st_label}  •  {ts_label}"
                with st.expander(header):
                    st.markdown(
                        f"**Status:** {render_badge(str(row['status']))} &nbsp;|&nbsp; "
                        f"**Model:** `{row['model'] or '—'}` &nbsp;|&nbsp; "
                        f"**Reading:** `{row['reading_id'] or '—'}` &nbsp;|&nbsp; "
                        f"**Action:** `{row['action_id'] or '—'}`",
                        unsafe_allow_html=True,
                    )
                    if bool(row["available"]):
                        st.markdown(f"**Failure Explanation:** {row['failure_explanation']}")
                        causes = row["likely_causes_parsed"] if "likely_causes_parsed" in row else []
                        recs = (
                            row["preventive_recommendations_parsed"]
                            if "preventive_recommendations_parsed" in row
                            else []
                        )
                        if causes:
                            st.markdown("**Likely Causes:** " + "; ".join(str(c) for c in causes))
                        if recs:
                            st.markdown("**Preventive Recommendations:** " + "; ".join(str(r) for r in recs))
                        st.caption(
                            f"Confidence: {row['confidence_note']} • "
                            f"Latency: {row['latency_ms'] or '—'} ms • "
                            f"Tokens: {row['total_tokens'] or '—'} • {ADVISORY_DISCLAIMER}"
                        )
                    else:
                        st.warning(
                            f"Unavailable ({row['status']}): {row['error_message'] or row['confidence_note']}"
                        )

    st.markdown("#### Implementation Status: Active vs. Planned Stack")
    ic1, ic2 = st.columns(2)
    with ic1:
        st.markdown(
            f"""
            <div class="sf-panel" style="border-left:3px solid {COLORS['normal']};">
                <div class="sf-panel-title"><span>✅ Implemented Now (Active)</span></div>
                <ul style="font-size:0.82rem;line-height:1.68;margin:0;padding-left:1.2rem;">
                    <li>Python 3.12 + FastAPI + SQLite backend (8 tables incl. <code>workflow_approvals</code>)</li>
                    <li>4 modular deterministic/rule-based factory agents</li>
                    <li>NVIDIA Nemotron advisory failure insights (<code>nvidia/nemotron-3.5-super-vl-120b-a12b</code>)</li>
                    <li>Human-in-the-loop approval via API, Streamlit &amp; n8n Community</li>
                    <li>Streamlit + Plotly dashboard with 2D factory floor Digital Twin</li>
                </ul>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with ic2:
        st.markdown(
            f"""
            <div class="sf-panel" style="border-left:3px solid {COLORS['accent_blue']};">
                <div class="sf-panel-title"><span>🔮 Planned Future Integrations (Not Yet Active)</span></div>
                <ul style="font-size:0.82rem;line-height:1.68;margin:0;padding-left:1.2rem;">
                    <li>NVIDIA NeMo Guardrails for industrial safety policy checks</li>
                    <li>NVIDIA Metropolis / PhysicsNeMo anomaly &amp; wear models</li>
                    <li>NVIDIA Omniverse &amp; OpenUSD real-time 3D Digital Twin sync</li>
                    <li>Jetson / edge telemetry ingestion (replacing simulator)</li>
                </ul>
            </div>
            """,
            unsafe_allow_html=True,
        )
