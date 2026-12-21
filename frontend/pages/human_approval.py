"""Human Approval Center page — safe human-in-the-loop control over critical actions."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.components.metric_cards import (
    render_empty_state,
    render_kpi_card,
    render_page_header,
)
from frontend.utils.api_client import FactoryAPIClient
from frontend.utils.database import DatabaseSnapshot, get_pending_actions_enriched
from frontend.utils.formatting import (
    COLORS,
    escape_html,
    format_status_label,
    format_timestamp,
    get_status_color,
    render_badge,
)


def _clear_dialog_state() -> None:
    """Clear modal confirmation state when dismissed or cancelled."""
    st.session_state.pop("pending_confirmation", None)
    st.session_state.pop("approval_submitting", None)


def _format_machine_condition(
    snapshot: DatabaseSnapshot,
    machine_id: str,
    reading_id: str | None,
    risk_score: float | None,
    risk_level: str | None,
) -> str:
    """Build a concise current machine condition string from existing snapshot tables."""
    parts: list[str] = []
    if risk_score is not None:
        parts.append(f"Risk {risk_score:.2f}/100 ({format_status_label(risk_level)})")

    if not snapshot.anomaly_reports.empty:
        anm_df = snapshot.anomaly_reports
        match = (
            anm_df[anm_df["reading_id"] == reading_id]
            if reading_id and "reading_id" in anm_df.columns
            else pd.DataFrame()
        )
        if match.empty:
            match = anm_df[anm_df["machine_id"] == machine_id]
        if not match.empty:
            status_val = str(match.iloc[0]["status"])
            parts.insert(0, format_status_label(status_val))

    if not snapshot.sensor_readings.empty:
        rdg_df = snapshot.sensor_readings
        rmatch = (
            rdg_df[rdg_df["reading_id"] == reading_id]
            if reading_id and "reading_id" in rdg_df.columns
            else pd.DataFrame()
        )
        if rmatch.empty:
            rmatch = rdg_df[rdg_df["machine_id"] == machine_id]
        if not rmatch.empty:
            rec = rmatch.iloc[0]
            parts.append(
                f"{float(rec['temperature']):.1f}°C, "
                f"{float(rec['vibration']):.2f} mm/s, "
                f"{float(rec['rpm']):.0f} RPM"
            )

    return " • ".join(parts) if parts else "Critical (pending operator review)"


def _evaluate_review_readiness(
    *,
    has_trigger: bool,
    sync_status: str,
    has_resume_callback: bool,
) -> dict[str, object]:
    """Determine n8n Wait registration state and whether human review controls are enabled.

    An action is only marked as linked to n8n once its Wait callback registration succeeds.
    Standalone actions (no trigger_id) remain approvable immediately.
    """
    if not has_trigger:
        return {
            "can_review": True,
            "is_n8n_linked": False,
            "sync_badge_status": "unlinked",
            "sync_label": "Standalone Mode (Not Linked to n8n)",
            "readiness_label": "Approval available",
            "readiness_badge_status": "normal",
            "help_text": "",
        }
    if sync_status == "waiting_for_approval" and has_resume_callback:
        return {
            "can_review": True,
            "is_n8n_linked": True,
            "sync_badge_status": "waiting_for_approval",
            "sync_label": "Waiting at n8n Wait Node",
            "readiness_label": "Approval available",
            "readiness_badge_status": "normal",
            "help_text": "",
        }
    if sync_status in {"sync_failed", "expired"}:
        return {
            "can_review": False,
            "is_n8n_linked": False,
            "sync_badge_status": sync_status,
            "sync_label": "n8n synchronization failed",
            "readiness_label": "n8n synchronization failed",
            "readiness_badge_status": "critical",
            "help_text": (
                "n8n synchronization failed or the Wait callback expired. "
                "Approval is disabled until the n8n workflow registers an active Wait callback."
            ),
        }
    return {
        "can_review": False,
        "is_n8n_linked": False,
        "sync_badge_status": "pending_approval",
        "sync_label": "Waiting for n8n registration",
        "readiness_label": "Waiting for n8n registration",
        "readiness_badge_status": "warning",
        "help_text": (
            "Waiting for n8n registration. Approve and Reject controls unlock automatically "
            "once n8n registers the Wait node — click Refresh Queue to check again."
        ),
    }


def _open_confirmation_dialog(
    *,
    ctx: dict,
    api_client: FactoryAPIClient,
    backend_online: bool,
    default_reviewer: str,
    default_note: str,
) -> None:
    """Render a centered Streamlit modal popup confirming Approve or Reject."""
    is_approve = ctx["verb"] == "approve"
    title = "Confirm Machine Approval" if is_approve else "Confirm Machine Rejection"
    confirm_label = "Confirm Approval" if is_approve else "Confirm Rejection"
    decision_badge = render_badge(
        "normal" if is_approve else "rejected",
        "APPROVE" if is_approve else "REJECT",
    )
    action_id = ctx["action_id"]
    machine_id = ctx["machine_id"]
    condition = ctx["condition"]
    sync_status = ctx.get("sync_status", "unlinked")
    sync_label = ctx.get("sync_label", format_status_label(sync_status))
    readiness_label = ctx.get("readiness_label", "Approval available")
    trigger_id_txt = ctx.get("trigger_id", "—")

    @st.dialog(title, width="small", dismissible=True, on_dismiss=_clear_dialog_state)
    def _modal() -> None:
        st.markdown(
            f"""
            <div style="background:var(--sf-bg-surface);border:1px solid var(--sf-border);
                border-left:3px solid {COLORS['normal'] if is_approve else COLORS['rejected']};
                border-radius:10px;padding:0.85rem 1rem;margin-bottom:0.8rem;font-size:0.83rem;
                line-height:1.65;color:var(--sf-text-secondary);">
                <div><strong style="color:var(--sf-text-primary);">Selected Decision:</strong> &nbsp;{decision_badge}</div>
                <div><strong style="color:var(--sf-text-primary);">Machine ID:</strong> <span class="sf-mono">{escape_html(machine_id)}</span></div>
                <div><strong style="color:var(--sf-text-primary);">Action ID:</strong> <span class="sf-mono">{escape_html(action_id)}</span></div>
                <div><strong style="color:var(--sf-text-primary);">Current Machine Condition:</strong> {escape_html(condition)}</div>
                <div><strong style="color:var(--sf-text-primary);">Approval Readiness:</strong> {escape_html(readiness_label)}</div>
                <div><strong style="color:var(--sf-text-primary);">n8n Sync Status:</strong> {escape_html(sync_label)} (Trigger: <span class="sf-mono">{escape_html(trigger_id_txt)}</span>)</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        reviewer_val = (
            st.text_input(
                "Reviewer Name",
                value=default_reviewer,
                key=f"dlg_reviewer_{action_id}_{ctx['verb']}",
            ).strip()
            or "dashboard_operator"
        )
        note_val = st.text_input(
            "Review Note",
            value=default_note,
            key=f"dlg_note_{action_id}_{ctx['verb']}",
        )

        if is_approve:
            st.caption(
                f"Confirming calls FastAPI `POST /actions/{action_id}/approve`, marks the simulated action as **executed**, "
                "and resumes any linked n8n Wait node."
            )
        else:
            st.caption(
                f"Confirming calls FastAPI `POST /actions/{action_id}/reject`, keeps the action **unexecuted**, "
                "and resumes any linked n8n Wait node on the rejection branch."
            )

        is_submitting = bool(st.session_state.get("approval_submitting", False))
        c1, c2 = st.columns(2)
        with c1:
            confirm_clicked = st.button(
                confirm_label,
                type="primary",
                disabled=(not backend_online) or is_submitting,
                width="stretch",
                key=f"dlg_confirm_{action_id}_{ctx['verb']}",
            )
        with c2:
            cancel_clicked = st.button(
                "Cancel",
                disabled=is_submitting,
                width="stretch",
                key=f"dlg_cancel_{action_id}_{ctx['verb']}",
            )

        if cancel_clicked:
            _clear_dialog_state()
            st.rerun()

        if confirm_clicked and not is_submitting:
            st.session_state["approval_submitting"] = True
            try:
                with st.spinner(f"Submitting {ctx['verb']} decision to FastAPI..."):
                    if is_approve:
                        res = api_client.approve_action(
                            action_id=action_id,
                            reviewer=reviewer_val,
                            note=note_val,
                        )
                    else:
                        res = api_client.reject_action(
                            action_id=action_id,
                            reviewer=reviewer_val,
                            note=note_val,
                        )

                if res.ok and res.data:
                    data = res.data
                    st.session_state["last_approval_api_response"] = data
                    sync_st = data.get("n8n_sync_status")
                    n8n_resumed = bool(data.get("n8n_resumed"))

                    if sync_st in {"sync_failed", "expired"}:
                        st.session_state["approval_feedback"] = (
                            "error",
                            "Action reviewed and recorded, but workflow synchronization did NOT resume. "
                            "Check System Settings for workflow diagnostics.",
                        )
                    elif sync_st == "unlinked":
                        st.session_state["approval_feedback"] = (
                            "info",
                            "Action reviewed and recorded successfully. "
                            "Workflow synchronization is not currently linked.",
                        )
                    elif n8n_resumed:
                        outcome_verb = "approved and executed in simulation" if data.get("executed") else "rejected and recorded"
                        st.session_state["approval_feedback"] = (
                            "success",
                            f"Action {outcome_verb} successfully. Workflow synchronization completed.",
                        )
                    else:
                        st.session_state["approval_feedback"] = (
                            "warning",
                            "Action reviewed and recorded. Workflow synchronization is pending or already completed.",
                        )
                else:
                    st.session_state["last_approval_api_response"] = res.data
                    st.session_state["approval_feedback"] = (
                        "error",
                        f"Unable to process review request: {res.error or 'Backend unreachable.'}",
                    )
            finally:
                _clear_dialog_state()
            st.rerun()

    _modal()


def _render_reviewed_history(snapshot: DatabaseSnapshot) -> None:
    """Display approved and rejected action history correlated with n8n sync status."""
    execs = snapshot.executions
    if execs.empty:
        return
    reviewed = execs[execs["status"].isin(["approved_and_executed", "rejected"])].copy()
    if reviewed.empty:
        return

    st.markdown("---")
    st.markdown(f"#### Approved & Rejected History ({len(reviewed)})")

    if not snapshot.workflow_approvals.empty and "action_id" in snapshot.workflow_approvals.columns:
        sync_cols = snapshot.workflow_approvals[["action_id", "workflow_sync_status", "trigger_id"]].drop_duplicates(
            subset=["action_id"]
        )
        reviewed = reviewed.merge(sync_cols, on="action_id", how="left")
    else:
        reviewed["workflow_sync_status"] = "unlinked"
        reviewed["trigger_id"] = None

    display = reviewed[
        [
            "action_id",
            "machine_id",
            "decision_type",
            "status",
            "executed",
            "reviewed_by",
            "reviewed_at",
        ]
    ].head(25).copy()
    display["decision_type"] = display["decision_type"].apply(format_status_label)
    display["status"] = display["status"].apply(format_status_label)
    display["executed"] = display["executed"].apply(lambda v: "Executed (Sim)" if v else "Not Executed")
    display["reviewed_by"] = display["reviewed_by"].fillna("—")
    display["reviewed_at"] = display["reviewed_at"].apply(lambda ts: format_timestamp(ts, include_seconds=False))
    display.columns = [
        "Action ID",
        "Machine",
        "Decision",
        "Review Outcome",
        "Execution Status",
        "Reviewer",
        "Reviewed At",
    ]
    st.dataframe(
        display,
        width="stretch",
        hide_index=True,
        column_config={
            "Action ID": st.column_config.TextColumn(width="small"),
            "Machine": st.column_config.TextColumn(width="small"),
            "Decision": st.column_config.TextColumn(width="medium"),
            "Review Outcome": st.column_config.TextColumn(width="medium"),
            "Execution Status": st.column_config.TextColumn(width="small"),
            "Reviewer": st.column_config.TextColumn(width="small"),
            "Reviewed At": st.column_config.TextColumn(width="medium"),
        },
    )

    with st.expander("Inspect Reviewed Action Details"):
        sel_id = st.selectbox(
            "Select Reviewed Action",
            options=reviewed["action_id"].astype(str).tolist(),
            key="ha_history_detail_select",
        )
        drow = reviewed[reviewed["action_id"].astype(str) == sel_id].iloc[0]
        sync_lbl = format_status_label(str(drow.get("workflow_sync_status") or "unlinked"))
        note_txt = str(drow.get("review_note") or "—") if pd.notna(drow.get("review_note")) and str(drow.get("review_note")).strip() else "—"
        st.markdown(
            "".join(
                [
                    '<div class="sf-meta-grid-2" style="padding:0.25rem 0;">',
                    f'<div><div class="sf-meta-label">Full Action ID</div><div class="sf-meta-value sf-mono">{escape_html(sel_id)}</div></div>',
                    f'<div><div class="sf-meta-label">Workflow Sync Status</div><div class="sf-meta-value">{escape_html(sync_lbl)}</div></div>',
                    f'<div><div class="sf-meta-label">Created At</div><div class="sf-meta-value sf-mono">{escape_html(format_timestamp(drow.get("created_at")))}</div></div>',
                    f'<div><div class="sf-meta-label">Executed At</div><div class="sf-meta-value sf-mono">{escape_html(format_timestamp(drow.get("executed_at")))}</div></div>',
                    '</div>',
                    f'<div style="font-size:0.82rem;color:var(--sf-text-secondary);margin-top:0.55rem;">'
                    f'<strong style="color:var(--sf-text-primary);">Review Note:</strong> {escape_html(note_txt)}<br>'
                    f'<strong style="color:var(--sf-text-primary);">Execution Message:</strong> {escape_html(drow.get("message") or "—")}</div>',
                ]
            ),
            unsafe_allow_html=True,
        )


def render(
    snapshot: DatabaseSnapshot,
    api_client: FactoryAPIClient,
    backend_online: bool,
    demo_mode: bool | None = None,
) -> None:
    """Render pending critical actions requiring operator approval or rejection."""
    if demo_mode is None:
        from frontend.utils.demo_data import is_demo_mode

        demo_mode = is_demo_mode()
    pending_df = get_pending_actions_enriched(snapshot) if snapshot.connected else pd.DataFrame()

    right_badges = render_badge(
        "critical" if not pending_df.empty else "normal",
        f"{len(pending_df)} Pending" if not pending_df.empty else "Queue Clear",
    )

    render_page_header(
        title="Human Approval Center",
        subtitle=(
            "Simulated pending, approved, and rejected examples. Real backend approval and rejection actions remain disabled in public mode."
            if demo_mode
            else "Critical actions remain blocked until n8n Wait registration completes (or standalone mode) and an operator confirms review."
        ),
        eyebrow="HUMAN-IN-THE-LOOP SAFETY GATE",
        right_html=right_badges,
    )

    if demo_mode:
        c_note, c_rst = st.columns([3.8, 1.2])
        with c_note:
            st.caption(
                "Real `Approve Action` / `Reject Action` buttons are disabled. Preview controls below update temporary browser session state only."
            )
        with c_rst:
            if st.button("↺ Reset Demo Queue", width="stretch", key="btn_reset_demo_queue"):
                from frontend.utils.demo_data import reset_session_demo_snapshot

                reset_session_demo_snapshot()
                st.rerun()
    elif not backend_online:
        st.error(
            "⚠️ **FastAPI backend is offline.** Approval and rejection actions are disabled until "
            f"`{api_client.base_url}` is reachable. No local state changes will be made."
        )

    last_feedback = st.session_state.pop("approval_feedback", None)
    if last_feedback:
        kind, msg = last_feedback[0], last_feedback[1]
        if kind == "success":
            st.success(msg)
        elif kind == "info":
            st.info(msg)
        elif kind == "warning":
            st.warning(msg)
        else:
            st.error(msg)

    execs = snapshot.executions
    total_approved = int((execs["status"] == "approved_and_executed").sum()) if not execs.empty else 0
    total_rejected = int((execs["status"] == "rejected").sum()) if not execs.empty else 0
    total_auto = int((execs["status"] == "executed").sum()) if not execs.empty else 0

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Pending Approval", len(pending_df), "Blocked from executing", COLORS["critical"] if not pending_df.empty else COLORS["normal"], "⏳")
    with k2:
        render_kpi_card("Approved & Executed", total_approved, "Operator-authorized", COLORS["normal"], "✅")
    with k3:
        render_kpi_card("Rejected", total_rejected, "Never executed", COLORS["rejected"], "🛑")
    with k4:
        render_kpi_card("Auto-Executed (Safe)", total_auto, "Non-critical rules", COLORS["executed"], "⚡")

    st.markdown("<div style='height:0.65rem'></div>", unsafe_allow_html=True)

    if not snapshot.connected:
        st.error(f"Database unavailable: {snapshot.error}")
        return

    if pending_df.empty:
        render_empty_state(
            "No pending critical actions",
            "All critical actions have been reviewed or no pending approvals are in the queue.",
        )
        _render_reviewed_history(snapshot)
        return

    if demo_mode:
        reviewer = "demo_visitor"
        note = "Session-only demo preview"
    else:
        with st.expander("Default Reviewer Credentials (applied to confirmations below)", expanded=False):
            rc1, rc2 = st.columns([1.2, 2.2])
            with rc1:
                reviewer = st.text_input(
                    "Reviewer Name",
                    value="dashboard_operator",
                    key="approval_reviewer",
                ).strip() or "dashboard_operator"
            with rc2:
                note = st.text_input(
                    "Review Note",
                    value="Reviewed from Smart Factory Dashboard",
                    key="approval_note",
                )

    hq1, hq2 = st.columns([3.8, 1.2])
    with hq1:
        st.markdown(f"#### Pending Critical Actions ({len(pending_df)})")
    with hq2:
        if st.button("🔄 Refresh Queue", width="stretch", key="btn_refresh_approval_queue"):
            st.rerun()

    pending_ids = set(pending_df["action_id"].astype(str).tolist())
    ready_ids: set[str] = set()
    active_confirm = st.session_state.get("pending_confirmation")
    if active_confirm and active_confirm.get("action_id") not in pending_ids:
        _clear_dialog_state()
        active_confirm = None

    for _, row in pending_df.iterrows():
        action_id = str(row["action_id"])
        machine_id = str(row["machine_id"])
        recommended = str(row["recommended_action"])
        priority = str(row["priority"])
        req_approval = bool(row["requires_approval"])
        created_ts = format_timestamp(row["created_at"])
        reading_id = str(row.get("reading_id")) if "reading_id" in row and pd.notna(row.get("reading_id")) else None
        risk_score = row.get("risk_score") if "risk_score" in row and pd.notna(row.get("risk_score")) else None
        risk_level = row.get("risk_level") if "risk_level" in row and pd.notna(row.get("risk_level")) else None
        rationale = str(row.get("rationale")) if "rationale" in row and pd.notna(row.get("rationale")) else "No rationale stored."
        rules = row.get("matched_rules_parsed") if "matched_rules_parsed" in row else []
        if not isinstance(rules, list):
            rules = []
        machine_condition = _format_machine_condition(
            snapshot=snapshot,
            machine_id=machine_id,
            reading_id=reading_id,
            risk_score=float(risk_score) if risk_score is not None else None,
            risk_level=str(risk_level) if risk_level is not None else None,
        )

        # Lookup secret-free n8n workflow sync status correlated strictly by action_id
        sync_status = "unlinked"
        trigger_id_raw = ""
        has_resume_callback = False
        sync_err_txt = ""
        if not snapshot.workflow_approvals.empty and "action_id" in snapshot.workflow_approvals.columns:
            sync_match = snapshot.workflow_approvals[snapshot.workflow_approvals["action_id"] == action_id]
            if not sync_match.empty:
                srow = sync_match.iloc[0]
                sync_status = str(srow["workflow_sync_status"])
                if pd.notna(srow.get("trigger_id")) and str(srow.get("trigger_id")).strip():
                    trigger_id_raw = str(srow["trigger_id"]).strip()
                if "has_resume_callback" in srow and pd.notna(srow.get("has_resume_callback")):
                    has_resume_callback = bool(int(srow["has_resume_callback"]))
                if pd.notna(srow.get("last_error")) and srow.get("last_error"):
                    sync_err_txt = str(srow["last_error"])

        trigger_id_txt = trigger_id_raw or "—"
        if demo_mode:
            can_review = False
            sync_label = "Simulated"
            readiness_label = "Demo Preview Only"
            readiness_help = (
                "This is a simulated critical action. Real workflow integrations and machine execution are "
                "disabled in this public demonstration. Use the session-only preview controls to explore the approval experience."
            )
            badge_group_html = "".join(
                [
                    render_badge("pending_approval", "Approval: Demo Pending"),
                    render_badge("pending", "Workflow: Simulated"),
                    render_badge("disabled", "Integration: Disabled in Public Demo"),
                    render_badge("warning", "Execution: Simulated – Not Executed"),
                ]
            )
        else:
            readiness = _evaluate_review_readiness(
                has_trigger=bool(trigger_id_raw),
                sync_status=sync_status,
                has_resume_callback=has_resume_callback,
            )
            can_review = bool(readiness["can_review"])
            if can_review:
                ready_ids.add(action_id)
            sync_label = str(readiness["sync_label"])
            readiness_label = str(readiness["readiness_label"])
            readiness_help = str(readiness["help_text"])

            exec_badge = render_badge("pending_approval", "Execution: Blocked (Not Executed)")
            sync_badge = render_badge(str(readiness["sync_badge_status"]), f"n8n: {sync_label}")
            readiness_badge = render_badge(str(readiness["readiness_badge_status"]), readiness_label)
            badge_group_html = "".join(
                [
                    render_badge("pending_approval", "Approval: Pending"),
                    readiness_badge,
                    sync_badge,
                    exec_badge,
                ]
            )

        risk_html = (
            f'<span class="sf-mono" style="color:{get_status_color(risk_level)};font-weight:700;">'
            f'{float(risk_score):.2f}/100 ({escape_html(format_status_label(risk_level))})</span>'
            if risk_score is not None
            else "N/A"
        )
        rules_html = (
            " ".join(f'<span class="sf-chip">{escape_html(r)}</span>' for r in rules)
            if rules
            else '<span style="color:var(--sf-text-muted);">—</span>'
        )
        corr_label = "Demo Scenario ID" if demo_mode else "Trigger Correlation"
        corr_value = "Simulated" if demo_mode else trigger_id_txt

        st.markdown(
            "".join(
                [
                    f'<div class="sf-panel" style="border-left:4px solid {COLORS["critical"]};">',
                    f'<div class="sf-panel-title" style="margin-bottom:0.25rem;">',
                    f'<span><span class="sf-mono" style="color:var(--sf-accent-cyan);">{escape_html(action_id)}</span>'
                    f' &nbsp;•&nbsp; <span class="sf-mono">{escape_html(machine_id)}</span></span>',
                    f'{render_badge(priority, f"Priority: {priority.upper()}")}',
                    f'</div>',
                    f'<div class="sf-badge-group">{badge_group_html}</div>',
                    f'<div style="font-size:0.68rem;text-transform:uppercase;letter-spacing:0.06em;color:var(--sf-accent-cyan);font-weight:700;margin-bottom:0.18rem;">Rule-Based Official Assessment &amp; Decision</div>',
                    f'<div style="font-size:0.93rem;font-weight:650;color:var(--sf-text-primary);margin-bottom:0.55rem;">{escape_html(recommended)}</div>',
                    f'<div class="sf-meta-grid" style="margin-bottom:0.55rem;">',
                    f'<div><div class="sf-meta-label">Risk Score</div><div class="sf-meta-value">{risk_html}</div></div>',
                    f'<div><div class="sf-meta-label">Human Approval Status</div><div class="sf-meta-value" style="color:{COLORS["warning"]};">{"Demo Pending" if demo_mode else ("Pending (Mandatory)" if req_approval else "Not Required")}</div></div>',
                    f'<div><div class="sf-meta-label">{corr_label}</div><div class="sf-meta-value sf-mono">{escape_html(corr_value)}</div></div>',
                    f'<div><div class="sf-meta-label">Created (UTC)</div><div class="sf-meta-value sf-mono">{escape_html(created_ts)}</div></div>',
                    f'</div>',
                    f'<div style="font-size:0.8rem;color:var(--sf-text-secondary);margin-bottom:0.45rem;line-height:1.45;">'
                    f'<strong style="color:var(--sf-text-primary);">Decision Rationale:</strong> {escape_html(rationale)}</div>',
                    f'<div style="display:flex;flex-wrap:wrap;gap:0.35rem;align-items:center;">'
                    f'<span style="font-size:0.72rem;color:var(--sf-text-muted);">Matched Rules:</span>{rules_html}</div>',
                    f'</div>',
                ]
            ),
            unsafe_allow_html=True,
        )
        if demo_mode:
            st.info(readiness_help)
        else:
            if sync_err_txt:
                st.error(f"n8n Sync Error: {sync_err_txt}")
            elif not can_review and readiness_help:
                if sync_status in {"sync_failed", "expired"}:
                    st.error(readiness_help)
                else:
                    st.info(readiness_help)

        if not snapshot.ai_insights.empty and "action_id" in snapshot.ai_insights.columns:
            ai_match = snapshot.ai_insights[snapshot.ai_insights["action_id"] == action_id]
            if not ai_match.empty:
                ai_row = ai_match.iloc[0]
                with st.expander(
                    f"AI Advisory – NVIDIA Nemotron ({format_status_label(str(ai_row['status']))})"
                ):
                    if bool(ai_row["available"]):
                        st.markdown(f"**Failure Explanation:** {ai_row['failure_explanation']}")
                        ai_recs = (
                            ai_row["preventive_recommendations_parsed"]
                            if "preventive_recommendations_parsed" in ai_row
                            else []
                        )
                        if ai_recs:
                            st.markdown(
                                "**Advisory Recommendations:**\n"
                                + "\n".join(f"- {r}" for r in ai_recs)
                            )
                    else:
                        st.info(
                            f"AI insight unavailable ({ai_row['status']}): "
                            f"{ai_row['error_message'] or ai_row['confidence_note']}"
                        )
                    st.caption(
                        "AI-generated recommendations are advisory only and do not directly control machine execution."
                    )

        controls_disabled = demo_mode or (not backend_online) or (not can_review)
        b1, b2, _ = st.columns([1.25, 1.25, 2.5])
        with b1:
            if st.button(
                "✅ Approve Action",
                type="primary",
                disabled=controls_disabled,
                width="stretch",
                key=f"btn_approve_{action_id}",
            ):
                st.session_state["pending_confirmation"] = {
                    "action_id": action_id,
                    "verb": "approve",
                    "machine_id": machine_id,
                    "condition": machine_condition,
                    "sync_status": sync_status,
                    "sync_label": sync_label,
                    "readiness_label": readiness_label,
                    "trigger_id": trigger_id_txt,
                }
                st.rerun()
        with b2:
            if st.button(
                "🛑 Reject Action",
                disabled=controls_disabled,
                width="stretch",
                key=f"btn_reject_{action_id}",
            ):
                st.session_state["pending_confirmation"] = {
                    "action_id": action_id,
                    "verb": "reject",
                    "machine_id": machine_id,
                    "condition": machine_condition,
                    "sync_status": sync_status,
                    "sync_label": sync_label,
                    "readiness_label": readiness_label,
                    "trigger_id": trigger_id_txt,
                }
                st.rerun()

        if demo_mode:
            from frontend.utils.demo_data import preview_demo_decision

            dp1, dp2, _ = st.columns([1.45, 1.45, 2.1])
            with dp1:
                if st.button(
                    "Preview Approval (Session Only)",
                    width="stretch",
                    key=f"btn_demo_approve_{action_id}",
                ):
                    preview_demo_decision(
                        action_id=action_id,
                        decision="approve",
                        reviewer=reviewer,
                        note=note,
                    )
                    st.rerun()
            with dp2:
                if st.button(
                    "Preview Rejection (Session Only)",
                    width="stretch",
                    key=f"btn_demo_reject_{action_id}",
                ):
                    preview_demo_decision(
                        action_id=action_id,
                        decision="reject",
                        reviewer=reviewer,
                        note=note,
                    )
                    st.rerun()
            st.caption(
                "These previews demonstrate approval and rejection interactions using temporary session state. "
                "They do not modify the database or trigger backend, n8n, Slack or machine actions."
            )

        st.markdown("<div style='height:0.5rem'></div>", unsafe_allow_html=True)

    _render_reviewed_history(snapshot)

    if active_confirm and active_confirm.get("action_id") not in ready_ids:
        _clear_dialog_state()
        active_confirm = None
    if (not demo_mode) and active_confirm and active_confirm.get("action_id") in ready_ids:
        _open_confirmation_dialog(
            ctx=active_confirm,
            api_client=api_client,
            backend_online=backend_online,
            default_reviewer=reviewer,
            default_note=note,
        )
