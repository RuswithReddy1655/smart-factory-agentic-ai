"""Execution History & Audit Log page with search, filtering, and detailed inspection."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.components.charts import (
    create_action_status_chart,
    create_priority_bar_chart,
)
from frontend.components.metric_cards import (
    render_empty_state,
    render_kpi_card,
    render_page_header,
)
from frontend.utils.database import DatabaseSnapshot, filter_pending_executions
from frontend.utils.formatting import (
    COLORS,
    escape_html,
    format_status_label,
    format_timestamp,
    get_status_color,
    render_badge,
)


def render(snapshot: DatabaseSnapshot, demo_mode: bool = False) -> None:
    """Display full execution history, search, filters, status charts, and detail inspector."""
    render_page_header(
        title="Execution History & Audit Trail",
        subtitle=(
            "Synthetic demonstration execution history and simulated operator decisions."
            if demo_mode
            else "Searchable record of simulated executions, human approvals, rejections, and immutable audit events."
        ),
        eyebrow="GOVERNANCE & TRACEABILITY",
        right_html=render_badge("warning", "DEMO MODE") if demo_mode else "",
    )

    if not snapshot.connected:
        st.error(f"Database unavailable: {snapshot.error}")
        return

    execs = snapshot.executions
    if execs.empty:
        render_empty_state(
            "No execution records yet",
            "Trigger a simulation from Overview or Agent Intelligence to record executions and approvals.",
        )
        return

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Total Records", len(execs), "All tracked actions", COLORS["accent_blue"], "📋")
    with k2:
        render_kpi_card("Approved", int((execs["status"] == "approved_and_executed").sum()), "Human-authorized", COLORS["normal"], "✅")
    with k3:
        render_kpi_card("Rejected", int((execs["status"] == "rejected").sum()), "Blocked from execution", COLORS["rejected"], "🛑")
    with k4:
        render_kpi_card("Pending", len(filter_pending_executions(execs)), "Awaiting decision", COLORS["pending"], "⏳")

    st.markdown("<div style='height:0.65rem'></div>", unsafe_allow_html=True)

    c1, c2 = st.columns(2)
    with c1:
        with st.container(border=True):
            st.plotly_chart(create_action_status_chart(execs), width="stretch", key="hist_status_pie")
    with c2:
        with st.container(border=True):
            st.plotly_chart(create_priority_bar_chart(execs), width="stretch", key="hist_priority_bar")

    # Filters & Search
    st.markdown("#### Execution Records")
    with st.container(border=True):
        fc1, fc2, fc3 = st.columns([2.0, 1.3, 1.4])
        with fc1:
            status_filter = st.radio(
                "Filter by Status",
                options=["All", "Approved", "Rejected", "Pending approval", "Executed"],
                horizontal=True,
                key="hist_status_filter",
            )
        with fc2:
            machine_options = ["All Machines"] + sorted(execs["machine_id"].dropna().unique().tolist())
            machine_filter = st.selectbox("Filter by Machine", options=machine_options, key="hist_machine_filter")
        with fc3:
            search_query = st.text_input(
                "Search (Action ID, Machine, Reviewer, Note)",
                value="",
                placeholder="e.g. act- or CNC-MILL-01",
                key="hist_search_query",
            ).strip().lower()

    filtered = execs.copy()
    status_map = {
        "Approved": ["approved_and_executed"],
        "Rejected": ["rejected"],
        "Pending approval": ["pending_approval"],
        "Executed": ["executed", "approved_and_executed"],
    }
    if status_filter in status_map:
        filtered = filtered[filtered["status"].isin(status_map[status_filter])]
    if machine_filter != "All Machines":
        filtered = filtered[filtered["machine_id"] == machine_filter]
    if search_query:
        mask = (
            filtered["action_id"].astype(str).str.lower().str.contains(search_query, na=False)
            | filtered["machine_id"].astype(str).str.lower().str.contains(search_query, na=False)
            | filtered["reviewed_by"].fillna("").astype(str).str.lower().str.contains(search_query, na=False)
            | filtered["review_note"].fillna("").astype(str).str.lower().str.contains(search_query, na=False)
            | filtered["decision_type"].astype(str).str.lower().str.contains(search_query, na=False)
        )
        filtered = filtered[mask]

    if filtered.empty:
        st.info("No execution records match the selected filters or search query.")
    else:
        display_df = filtered[
            [
                "action_id",
                "machine_id",
                "decision_type",
                "priority",
                "status",
                "executed",
                "reviewed_by",
                "review_note",
                "created_at",
                "reviewed_at",
                "executed_at",
            ]
        ].copy()
        display_df["decision_type"] = display_df["decision_type"].apply(format_status_label)
        display_df["priority"] = display_df["priority"].apply(lambda x: str(x).title())
        display_df["status"] = display_df["status"].apply(format_status_label)
        display_df["executed"] = display_df["executed"].apply(lambda v: "Yes" if v else "No")
        display_df["reviewed_by"] = display_df["reviewed_by"].fillna("—")
        display_df["review_note"] = display_df["review_note"].fillna("").replace("", "—")
        for col in ("created_at", "reviewed_at", "executed_at"):
            display_df[col] = display_df[col].apply(format_timestamp)
        display_df.columns = [
            "Action ID",
            "Machine ID",
            "Decision Type",
            "Priority",
            "Status",
            "Executed",
            "Reviewer",
            "Review Note",
            "Created (UTC)",
            "Reviewed (UTC)",
            "Executed (UTC)",
        ]
        st.dataframe(display_df, width="stretch", hide_index=True)

        # Detailed Execution View
        st.markdown("#### Detailed Execution Inspector")
        selected_id = st.selectbox(
            "Select Action ID to Inspect",
            options=filtered["action_id"].astype(str).tolist(),
            key="hist_detail_action_id",
        )
        erow = filtered[filtered["action_id"].astype(str) == selected_id].iloc[0]
        exec_st = str(erow["status"])
        sync_status = "unlinked"
        trigger_id_txt = "—"
        if not snapshot.workflow_approvals.empty and "action_id" in snapshot.workflow_approvals.columns:
            sm = snapshot.workflow_approvals[snapshot.workflow_approvals["action_id"] == selected_id]
            if not sm.empty:
                sync_status = str(sm.iloc[0]["workflow_sync_status"])
                if pd.notna(sm.iloc[0].get("trigger_id")) and sm.iloc[0].get("trigger_id"):
                    trigger_id_txt = str(sm.iloc[0]["trigger_id"])

        rationale_txt = "—"
        if not snapshot.decisions.empty and "action_id" in snapshot.decisions.columns:
            dm = snapshot.decisions[snapshot.decisions["action_id"] == selected_id]
            if not dm.empty and pd.notna(dm.iloc[0].get("rationale")):
                rationale_txt = str(dm.iloc[0]["rationale"])

        st.markdown(
            f"""
            <div class="sf-panel" style="border-left:3px solid {get_status_color(exec_st)};">
                <div class="sf-panel-title">
                    <span><span class="sf-mono">{escape_html(selected_id)}</span> &nbsp;•&nbsp; <span class="sf-mono">{escape_html(erow['machine_id'])}</span></span>
                    <span class="sf-header-actions">
                        {render_badge(str(erow['priority']), f"Priority: {str(erow['priority']).upper()}")}
                        {render_badge(exec_st)}
                        {render_badge(sync_status, f"n8n: {format_status_label(sync_status)}")}
                    </span>
                </div>
                <div class="sf-meta-grid">
                    <div><div class="sf-meta-label">Decision Type</div><div class="sf-meta-value">{escape_html(format_status_label(str(erow['decision_type'])))}</div></div>
                    <div><div class="sf-meta-label">Executed</div><div class="sf-meta-value">{'Yes (Simulated)' if bool(erow['executed']) else 'No (Blocked)'}</div></div>
                    <div><div class="sf-meta-label">Reviewer</div><div class="sf-meta-value">{escape_html(erow['reviewed_by'] if pd.notna(erow['reviewed_by']) else '—')}</div></div>
                    <div><div class="sf-meta-label">Trigger ID</div><div class="sf-meta-value sf-mono">{escape_html(trigger_id_txt)}</div></div>
                    <div><div class="sf-meta-label">Created (UTC)</div><div class="sf-meta-value sf-mono">{escape_html(format_timestamp(erow['created_at']))}</div></div>
                    <div><div class="sf-meta-label">Reviewed (UTC)</div><div class="sf-meta-value sf-mono">{escape_html(format_timestamp(erow['reviewed_at']))}</div></div>
                    <div><div class="sf-meta-label">Executed (UTC)</div><div class="sf-meta-value sf-mono">{escape_html(format_timestamp(erow['executed_at']))}</div></div>
                    <div><div class="sf-meta-label">Review Note</div><div class="sf-meta-value">{escape_html(erow['review_note'] if pd.notna(erow['review_note']) and erow['review_note'] else '—')}</div></div>
                </div>
                <div style="font-size:0.81rem;color:var(--sf-text-secondary);margin-top:0.65rem;padding-top:0.55rem;border-top:1px solid var(--sf-border);">
                    <strong style="color:var(--sf-text-primary);">Message:</strong> {escape_html(erow['message'])}<br>
                    <strong style="color:var(--sf-text-primary);">Decision Rationale:</strong> {escape_html(rationale_txt)}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # Audit Logs viewer
    st.markdown("#### Immutable Audit Log (`audit_logs`)")
    logs = snapshot.audit_logs
    if logs.empty:
        st.info("No audit log entries recorded yet.")
    else:
        log_df = logs[["timestamp", "event_type", "machine_id", "action_id", "details_json"]].head(40).copy()
        log_df["timestamp"] = log_df["timestamp"].apply(format_timestamp)
        log_df.columns = ["Timestamp (UTC)", "Event", "Machine ID", "Action ID", "Details (JSON)"]
        st.dataframe(log_df, width="stretch", hide_index=True)
