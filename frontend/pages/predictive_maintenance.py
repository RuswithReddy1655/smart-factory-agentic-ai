"""Predictive Maintenance page backed by existing risk_assessments and ai_insights tables."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.components.charts import (
    create_risk_breakdown_chart,
    create_risk_gauge,
    create_risk_history_chart,
)
from frontend.components.metric_cards import (
    render_empty_state,
    render_kpi_card,
    render_page_header,
)
from frontend.utils.database import DatabaseSnapshot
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


def _priority_for_risk(risk_level: str) -> tuple[str, str]:
    mapping = {
        "critical": ("P1 — Immediate Action", COLORS["critical"]),
        "high": ("P2 — Urgent Inspection", "#fb923c"),
        "medium": ("P3 — Scheduled Maintenance", COLORS["warning"]),
        "low": ("P4 — Routine Monitoring", COLORS["normal"]),
    }
    return mapping.get(risk_level.lower(), ("Unclassified", COLORS["text_muted"]))


def _render_ai_advisory_section(snapshot: DatabaseSnapshot, selected_machine: str) -> None:
    """Render NVIDIA Nemotron historical advisory insight cleanly separated from rule-based risk."""
    st.markdown("---")
    st.markdown("### NVIDIA Nemotron – AI Maintenance Advisory")
    st.caption(f"**AI Advisory – NVIDIA Nemotron** • {ADVISORY_DISCLAIMER}")

    ai_df = snapshot.ai_insights
    if ai_df.empty:
        render_empty_state(
            "No AI insights recorded yet",
            "Trigger a warning or critical simulation (or pass include_ai_insights=true) via "
            "POST /agents/run to generate and store NVIDIA Nemotron advisory insights.",
        )
        return

    filtered_ai = (
        ai_df if selected_machine == "All Machines" else ai_df[ai_df["machine_id"] == selected_machine]
    )
    if filtered_ai.empty:
        st.info(f"No AI insights stored for machine `{selected_machine}` yet.")
        return

    latest_ai = filtered_ai.iloc[0]
    ai_status = str(latest_ai["status"])
    ai_color = get_status_color(ai_status)
    available = bool(latest_ai["available"])
    causes = latest_ai["likely_causes_parsed"] if "likely_causes_parsed" in latest_ai else []
    recs = (
        latest_ai["preventive_recommendations_parsed"]
        if "preventive_recommendations_parsed" in latest_ai
        else []
    )
    latency_txt = (
        f"{float(latest_ai['latency_ms']):.1f} ms"
        if latest_ai["latency_ms"] is not None and str(latest_ai["latency_ms"]) != "nan"
        else "—"
    )
    prompt_tok = int(latest_ai["prompt_tokens"]) if latest_ai["prompt_tokens"] is not None and str(latest_ai["prompt_tokens"]) != "nan" else 0
    comp_tok = int(latest_ai["completion_tokens"]) if latest_ai["completion_tokens"] is not None and str(latest_ai["completion_tokens"]) != "nan" else 0
    total_tok = int(latest_ai["total_tokens"]) if latest_ai["total_tokens"] is not None and str(latest_ai["total_tokens"]) != "nan" else 0
    tok_txt = f"{total_tok} total ({prompt_tok} prompt / {comp_tok} completion)" if total_tok > 0 else "—"

    st.markdown(
        f"""
        <div class="sf-panel" style="border-left:3px solid {ai_color};">
            <div class="sf-panel-title">
                <span>AI Advisory – NVIDIA Nemotron • <span class="sf-mono">{escape_html(latest_ai['insight_id'])}</span></span>
                {render_badge(ai_status)}
            </div>
            <div class="sf-meta-grid-3">
                <div><div class="sf-meta-label">Machine ID</div><div class="sf-meta-value sf-mono">{escape_html(latest_ai['machine_id'])}</div></div>
                <div><div class="sf-meta-label">Reading ID</div><div class="sf-meta-value sf-mono">{escape_html(latest_ai['reading_id'] or '—')}</div></div>
                <div><div class="sf-meta-label">Model</div><div class="sf-meta-value sf-mono">{escape_html(latest_ai['model'] or '—')}</div></div>
                <div><div class="sf-meta-label">AI Latency</div><div class="sf-meta-value sf-mono">{escape_html(latency_txt)}</div></div>
                <div><div class="sf-meta-label">Token Usage</div><div class="sf-meta-value sf-mono">{escape_html(tok_txt)}</div></div>
                <div><div class="sf-meta-label">Timestamp (UTC)</div><div class="sf-meta-value sf-mono">{escape_html(format_timestamp(latest_ai['created_at']))}</div></div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if available:
        st.markdown(
            f"""
            <div class="sf-panel">
                <div class="sf-panel-title"><span>Failure Explanation (AI Advisory)</span></div>
                <div style="font-size:0.86rem;color:var(--sf-text-primary);line-height:1.55;">
                    {escape_html(latest_ai['failure_explanation'])}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        ac1, ac2 = st.columns(2)
        with ac1:
            st.markdown("##### Likely Causes")
            if causes:
                for item in causes:
                    st.markdown(
                        f'<div class="sf-alert-row" style="--sev-color:{COLORS["accent_cyan"]};">'
                        f'<div class="sf-alert-body" style="color:var(--sf-text-primary);margin-top:0;">• {escape_html(item)}</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
            else:
                st.info("No likely causes listed.")
        with ac2:
            st.markdown("##### Preventive Recommendations (AI Advisory)")
            if recs:
                for item in recs:
                    st.markdown(
                        f'<div class="sf-alert-row" style="--sev-color:{COLORS["normal"]};">'
                        f'<div class="sf-alert-body" style="color:var(--sf-text-primary);margin-top:0;">• {escape_html(item)}</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
            else:
                st.info("No preventive recommendations listed.")

        st.info(
            f"**Confidence Note:** {latest_ai['confidence_note'] or 'Advisory only.'}  \n"
            f"{ADVISORY_DISCLAIMER}"
        )
    else:
        err_msg = latest_ai["error_message"] or latest_ai["confidence_note"] or "No AI content available."
        st.warning(f"AI insight unavailable (`{ai_status}`): {err_msg}  \n{ADVISORY_DISCLAIMER}")


def render(snapshot: DatabaseSnapshot, demo_mode: bool = False) -> None:
    """Display transparent rule-based risk assessments from PredictiveAgent."""
    render_page_header(
        title="Predictive Maintenance",
        subtitle=(
            "Sample rule-based failure risk assessments and synthetic advisory examples (no live NVIDIA API calls)."
            if demo_mode
            else "Authoritative failure risk scores (0–100) from backend/agents/predictive_agent.py with advisory NVIDIA Nemotron insights."
        ),
        eyebrow="RISK INTELLIGENCE",
        right_html=render_badge("warning", "DEMO MODE") if demo_mode else "",
    )

    if not snapshot.connected:
        st.error(f"Database unavailable: {snapshot.error}")
        return

    risks = snapshot.risk_assessments
    if risks.empty:
        render_empty_state(
            "No risk assessments recorded yet",
            "Run the multi-agent pipeline from Overview or Agent Intelligence to populate risk_assessments.",
        )
        return

    machine_ids = sorted(risks["machine_id"].dropna().unique().tolist())
    selected_machine = st.selectbox("Select Machine ID", options=["All Machines"] + machine_ids, key="pred_machine_select")

    filtered = risks if selected_machine == "All Machines" else risks[risks["machine_id"] == selected_machine]
    latest = filtered.iloc[0]
    score = float(latest["risk_score"])
    risk_level = str(latest["risk_level"])
    level_color = get_status_color(risk_level)
    priority_label, priority_color = _priority_for_risk(risk_level)

    if risk_level == "critical":
        st.error(
            f"🚨 **Critical maintenance risk detected on `{latest['machine_id']}` ({score:.2f}/100)** — "
            f"Estimated failure window: **{latest['estimated_failure_window']}**. "
            "Human review is required before any emergency shutdown action."
        )

    st.markdown("#### Rule-Based Official Assessment — Telemetry Risk Summary")
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Latest Risk Score", f"{score:.2f} / 100", f"Machine: {latest['machine_id']}", level_color, "🎯")
    with k2:
        render_kpi_card("Maintenance Priority", priority_label.split(" — ")[0], priority_label.split(" — ")[-1], priority_color, "🛠️")
    with k3:
        render_kpi_card("Avg Historical Risk", f"{float(filtered['risk_score'].mean()):.2f}", f"{len(filtered)} assessment(s)", COLORS["accent_cyan"], "📈")
    with k4:
        render_kpi_card("Critical Events", int((filtered["risk_level"] == "critical").sum()), "Score ≥ 80.0", COLORS["critical"], "🚨")

    st.markdown("<div style='height:0.65rem'></div>", unsafe_allow_html=True)

    c1, c2 = st.columns([1.0, 1.25])
    with c1:
        with st.container(border=True):
            st.plotly_chart(create_risk_gauge(score, risk_level), width="stretch", key="pred_risk_gauge")
            st.markdown(
                f"""
                <div style="text-align:center;font-size:0.84rem;color:var(--sf-text-secondary);padding-bottom:0.2rem;">
                    {render_badge(risk_level)} &nbsp; {render_badge(risk_level, priority_label)}<br>
                    <div style="margin-top:0.5rem;">
                        <strong style="color:var(--sf-text-primary);">Estimated Failure Window:</strong><br>
                        <span style="color:{level_color};font-weight:700;">{escape_html(latest['estimated_failure_window'])}</span>
                    </div>
                    <div style="font-size:0.72rem;color:var(--sf-text-muted);margin-top:0.35rem;">
                        Assessed: {escape_html(format_timestamp(latest['timestamp']))}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with c2:
        with st.container(border=True):
            breakdown = latest["score_breakdown_parsed"] if "score_breakdown_parsed" in latest else {}
            st.plotly_chart(
                create_risk_breakdown_chart(breakdown),
                width="stretch",
                key="pred_breakdown_chart",
            )
            st.caption(
                "Displayed directly from SQLite `risk_assessments.score_breakdown_json` produced by `PredictiveAgent` "
                "(no duplicate scoring logic in the frontend)."
            )

    # Recommendations + Risk History
    st.markdown("#### Rule-Based Official Assessment")
    rec_col, hist_col = st.columns([1.0, 1.35])
    with rec_col:
        st.markdown("##### Rule-Based Maintenance Recommendations")
        recs = latest["recommendations_parsed"] if "recommendations_parsed" in latest else []
        if recs:
            items_html = "".join(
                f'<div class="sf-alert-row" style="--sev-color:{level_color};">'
                f'<div class="sf-alert-body" style="color:var(--sf-text-primary);margin-top:0;">• {escape_html(r)}</div>'
                f'</div>'
                for r in recs
            )
            st.markdown(items_html, unsafe_allow_html=True)
        else:
            st.info("No recommendations stored for this assessment.")

        # Compact anomaly summary for selected scope
        anm_df = snapshot.anomaly_reports
        if not anm_df.empty:
            anm_scope = anm_df if selected_machine == "All Machines" else anm_df[anm_df["machine_id"] == selected_machine]
            crit_anm = int((anm_scope["status"] == "critical").sum())
            warn_anm = int((anm_scope["status"] == "warning").sum())
            st.markdown(
                f"""
                <div class="sf-panel" style="margin-top:0.65rem;">
                    <div class="sf-meta-label">Anomaly Summary ({escape_html(selected_machine)})</div>
                    <div class="sf-meta-grid-3" style="margin-top:0.35rem;">
                        <div><div class="sf-meta-label">Total Reports</div><div class="sf-meta-value sf-mono">{len(anm_scope)}</div></div>
                        <div><div class="sf-meta-label">Warning</div><div class="sf-meta-value sf-mono" style="color:{COLORS['warning']};">{warn_anm}</div></div>
                        <div><div class="sf-meta-label">Critical</div><div class="sf-meta-value sf-mono" style="color:{COLORS['critical']};">{crit_anm}</div></div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with hist_col:
        with st.container(border=True):
            st.plotly_chart(create_risk_history_chart(filtered), width="stretch", key="pred_history_chart")

    _render_ai_advisory_section(snapshot=snapshot, selected_machine=selected_machine)

    st.markdown("#### Risk Assessment History (Rule-Based Official Assessment)")
    table_df = filtered[
        ["timestamp", "assessment_id", "machine_id", "risk_score", "risk_level", "estimated_failure_window", "summary"]
    ].copy()
    table_df["timestamp"] = table_df["timestamp"].apply(format_timestamp)
    table_df["risk_level"] = table_df["risk_level"].apply(format_status_label)
    table_df.columns = ["Timestamp (UTC)", "Assessment ID", "Machine", "Risk Score", "Category", "Failure Window", "Summary"]
    st.dataframe(table_df, width="stretch", hide_index=True)
