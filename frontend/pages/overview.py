"""Overview Dashboard page."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.components.alerts import render_alert_feed, render_simulator_panel
from frontend.components.charts import (
    create_health_distribution_donut,
    create_health_gauge,
)
from frontend.components.machine_status import render_machine_card
from frontend.components.metric_cards import (
    render_empty_state,
    render_kpi_card,
    render_page_header,
)
from frontend.utils.api_client import FactoryAPIClient
from frontend.utils.database import DatabaseSnapshot, compute_overview_kpis
from frontend.utils.formatting import (
    COLORS,
    escape_html,
    format_status_label,
    format_timestamp,
    get_status_color,
    render_badge,
)


def render(
    snapshot: DatabaseSnapshot,
    api_client: FactoryAPIClient,
    demo_mode: bool = False,
) -> None:
    """Render the executive factory overview."""
    kpis = compute_overview_kpis(snapshot)

    header_badges: list[str] = []
    if kpis["factory_health_score"] is not None:
        score = kpis["factory_health_score"]
        state = "normal" if score >= 70 else "warning" if score >= 40 else "critical"
        header_badges.append(render_badge(state, f"Health Score: {score:.1f}%"))

    render_page_header(
        title="Factory Operations Overview",
        subtitle=(
            "Overview of simulated factory health, machine conditions, alerts and maintenance insights."
            if demo_mode
            else "Real-time view of machine health, active alerts, agent decisions, and pending approvals."
        ),
        eyebrow="COMMAND CENTER",
        right_html="".join(header_badges),
    )

    if not snapshot.connected:
        st.error(f"Database unavailable: {snapshot.error}")
        return

    # Row 1: Asset Health KPIs
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            "Total / Active Machines",
            kpis["total_machines"],
            "Synthetic machine records" if demo_mode else "Valid tracked assets in SQLite",
            COLORS["accent_blue"],
            "🏭",
        )
    with c2:
        render_kpi_card("Healthy Machines", kpis["operational_machines"], "Latest status: normal", COLORS["normal"], "🟢")
    with c3:
        render_kpi_card("Warning Machines", kpis["warning_machines"], "Threshold warning active", COLORS["warning"], "🟡")
    with c4:
        render_kpi_card("Critical Machines", kpis["critical_machines"], "Critical alert active", COLORS["critical"], "🔴")

    st.markdown("<div style='height:0.55rem'></div>", unsafe_allow_html=True)

    # Row 2: Telemetry, AI & Approval KPIs
    c5, c6, c7, c8 = st.columns(4)
    avg_risk_display = f"{kpis['average_risk_score']:.2f}" if kpis["average_risk_score"] is not None else "—"
    avg_risk_accent = (
        COLORS["critical"] if (kpis["average_risk_score"] or 0) >= 80
        else "#fb923c" if (kpis["average_risk_score"] or 0) >= 60
        else COLORS["warning"] if (kpis["average_risk_score"] or 0) >= 30
        else COLORS["normal"] if kpis["average_risk_score"] is not None
        else COLORS["text_muted"]
    )
    with c5:
        render_kpi_card(
            "Sensor Readings",
            kpis["total_readings"],
            "Synthetic sensor readings" if demo_mode else "Validated telemetry rows",
            COLORS["accent_cyan"],
            "📡",
        )
    with c6:
        render_kpi_card(
            "Detected Anomalies",
            kpis["detected_anomalies"],
            f"Across {kpis['anomaly_report_count']} report(s)",
            COLORS["warning"],
            "⚠️",
        )
    with c7:
        render_kpi_card("Average Risk Score", avg_risk_display, "Mean across assessments", avg_risk_accent, "🧠")
    with c8:
        render_kpi_card(
            "Pending Approvals",
            kpis["pending_approvals"],
            "Blocked awaiting review",
            COLORS["critical"] if kpis["pending_approvals"] > 0 else COLORS["normal"],
            "🛡️",
        )

    st.markdown("<div style='height:0.75rem'></div>", unsafe_allow_html=True)

    if snapshot.is_empty:
        render_empty_state(
            "Database is currently empty",
            "No sensor readings or agent runs are stored yet. Use the Scenario Simulator below "
            "to generate real simulated telemetry via POST /agents/run.",
        )
    else:
        g1, g2 = st.columns(2)
        with g1:
            with st.container(border=True):
                st.plotly_chart(
                    create_health_gauge(kpis["factory_health_score"], "Overall Factory Health Index"),
                    width="stretch",
                    key="overview_health_gauge",
                )
                st.caption(f"Formula: `{kpis['health_formula']}`")
        with g2:
            with st.container(border=True):
                st.plotly_chart(
                    create_health_distribution_donut(
                        kpis["operational_machines"],
                        kpis["warning_machines"],
                        kpis["critical_machines"],
                    ),
                    width="stretch",
                    key="overview_health_donut",
                )
                st.caption(
                    "Computed from synthetic sample sensor readings."
                    if demo_mode
                    else "Computed from each valid machine's latest sensor reading."
                )

        # Machine status snapshot grid & recent alerts
        left, right = st.columns([1.2, 1.0])
        with left:
            st.markdown(f"#### Machine Status Snapshot ({kpis['total_machines']} active)")
            machine_df: pd.DataFrame = kpis["machine_status_df"]
            if len(machine_df) >= 2:
                mc1, mc2 = st.columns(2)
                for idx, (_, mrow) in enumerate(machine_df.iterrows()):
                    with (mc1 if idx % 2 == 0 else mc2):
                        render_machine_card(mrow.to_dict())
            else:
                for _, mrow in machine_df.iterrows():
                    render_machine_card(mrow.to_dict())
            if kpis["excluded_machine_ids"]:
                bad_list = ", ".join(f"`{mid}`" for mid in kpis["excluded_machine_ids"])
                st.caption(
                    f"Excluded invalid test machine ID(s): {bad_list} "
                    f"({snapshot.total_excluded_records} raw row(s) preserved unmodified in SQLite; "
                    "see **System Settings**)."
                )

        with right:
            st.markdown("#### Recent Alerts")
            render_alert_feed(snapshot.anomaly_reports, max_items=4)

        # Agent Activity Summary strip
        latest_anm = snapshot.anomaly_reports.iloc[0] if not snapshot.anomaly_reports.empty else None
        latest_rsk = snapshot.risk_assessments.iloc[0] if not snapshot.risk_assessments.empty else None
        latest_dec = snapshot.decisions.iloc[0] if not snapshot.decisions.empty else None
        latest_exe = snapshot.executions.iloc[0] if not snapshot.executions.empty else None

        st.markdown("#### Agent Activity Summary")
        ac1, ac2, ac3, ac4 = st.columns(4)
        agent_summaries = [
            ("Monitoring Agent", latest_anm["status"] if latest_anm is not None else "unknown",
             f"{latest_anm['machine_id']} • {format_status_label(str(latest_anm['status']))}" if latest_anm is not None else "Idle",
             format_timestamp(latest_anm["timestamp"]) if latest_anm is not None else "—"),
            ("Predictive Agent", latest_rsk["risk_level"] if latest_rsk is not None else "unknown",
             f"Risk {float(latest_rsk['risk_score']):.1f}/100" if latest_rsk is not None else "Idle",
             format_timestamp(latest_rsk["timestamp"]) if latest_rsk is not None else "—"),
            ("Decision Agent", latest_dec["priority"] if latest_dec is not None else "unknown",
             format_status_label(str(latest_dec["decision_type"])) if latest_dec is not None else "Idle",
             format_timestamp(latest_dec["timestamp"]) if latest_dec is not None else "—"),
            ("Orchestration Agent", latest_exe["status"] if latest_exe is not None else "unknown",
             format_status_label(str(latest_exe["status"])) if latest_exe is not None else "Idle",
             format_timestamp(latest_exe["created_at"]) if latest_exe is not None else "—"),
        ]
        for col, (name, st_val, detail, ts_txt) in zip((ac1, ac2, ac3, ac4), agent_summaries):
            with col:
                st.markdown(
                    f"""
                    <div class="sf-panel" style="border-left:3px solid {get_status_color(str(st_val))};padding:0.78rem 0.9rem;">
                        <div class="sf-meta-label">{escape_html(name)}</div>
                        <div style="font-size:0.84rem;font-weight:650;color:var(--sf-text-primary);margin:0.15rem 0 0.25rem 0;">
                            {escape_html(detail)}
                        </div>
                        <div style="font-size:0.7rem;color:var(--sf-text-muted);">{escape_html(ts_txt)}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        # Latest readings, decisions & recent execution history in clean tabs
        tab_rdg, tab_dec, tab_exe = st.tabs([
            "Latest Machine Readings",
            "Latest Agent Decisions",
            "Recent Execution History",
        ])
        with tab_rdg:
            if not snapshot.sensor_readings.empty:
                act_df = snapshot.sensor_readings.head(10)[
                    ["timestamp", "machine_id", "temperature", "vibration", "rpm", "scenario"]
                ].copy()
                act_df["timestamp"] = act_df["timestamp"].apply(format_timestamp)
                act_df.columns = ["Timestamp (UTC)", "Machine", "Temp (°C)", "Vib (mm/s)", "RPM", "Scenario"]
                st.dataframe(act_df, width="stretch", hide_index=True)
            else:
                st.info("No machine readings recorded yet.")
        with tab_dec:
            if not snapshot.decisions.empty:
                dec_df = snapshot.decisions.head(10)[
                    ["timestamp", "action_id", "machine_id", "decision_type", "priority", "requires_approval"]
                ].copy()
                dec_df["timestamp"] = dec_df["timestamp"].apply(format_timestamp)
                dec_df["decision_type"] = dec_df["decision_type"].apply(format_status_label)
                dec_df["priority"] = dec_df["priority"].apply(lambda x: str(x).title())
                dec_df["requires_approval"] = dec_df["requires_approval"].apply(lambda v: "Yes" if v else "No")
                dec_df.columns = ["Timestamp (UTC)", "Action ID", "Machine", "Decision", "Priority", "Approval Req."]
                st.dataframe(dec_df, width="stretch", hide_index=True)
            else:
                st.info("No agent decisions recorded yet.")
        with tab_exe:
            if not snapshot.executions.empty:
                exe_df = snapshot.executions.head(10)[
                    ["created_at", "action_id", "machine_id", "decision_type", "status", "executed", "reviewed_by"]
                ].copy()
                exe_df["created_at"] = exe_df["created_at"].apply(format_timestamp)
                exe_df["decision_type"] = exe_df["decision_type"].apply(format_status_label)
                exe_df["status"] = exe_df["status"].apply(format_status_label)
                exe_df["executed"] = exe_df["executed"].apply(lambda v: "Yes" if v else "No")
                exe_df["reviewed_by"] = exe_df["reviewed_by"].fillna("—")
                exe_df.columns = ["Created (UTC)", "Action ID", "Machine", "Decision", "Status", "Executed", "Reviewer"]
                st.dataframe(exe_df, width="stretch", hide_index=True)
            else:
                st.info("No execution history recorded yet.")

    st.markdown("---")
    with st.container(border=True):
        render_simulator_panel(
            api_client=api_client,
            default_machine_id="CNC-MILL-01",
            key_prefix="overview_sim",
            title="Scenario Simulator",
            compact=True,
            demo_mode=demo_mode,
        )
