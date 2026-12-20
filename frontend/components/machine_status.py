"""Machine status cards and telemetry indicator strips."""

from __future__ import annotations

from typing import Any

import streamlit as st

from backend.config import RPM_THRESHOLDS, TEMPERATURE_THRESHOLDS, VIBRATION_THRESHOLDS
from frontend.utils.formatting import (
    classify_metric_status,
    escape_html,
    format_timestamp,
    get_status_color,
    render_badge,
)


def render_machine_card(row: dict[str, Any]) -> None:
    """Render a crisp, responsive status card for a single factory asset."""
    status = str(row.get("status") or "normal")
    color = get_status_color(status)
    temp = row.get("temperature")
    vib = row.get("vibration")
    rpm = row.get("rpm")
    risk = row.get("risk_score")

    t_status = classify_metric_status(
        temp, TEMPERATURE_THRESHOLDS.normal_min, TEMPERATURE_THRESHOLDS.normal_max,
        TEMPERATURE_THRESHOLDS.warning_min, TEMPERATURE_THRESHOLDS.warning_max,
    )
    v_status = classify_metric_status(
        vib, VIBRATION_THRESHOLDS.normal_min, VIBRATION_THRESHOLDS.normal_max,
        VIBRATION_THRESHOLDS.warning_min, VIBRATION_THRESHOLDS.warning_max,
    )
    r_status = classify_metric_status(
        rpm, RPM_THRESHOLDS.normal_min, RPM_THRESHOLDS.normal_max,
        RPM_THRESHOLDS.warning_min, RPM_THRESHOLDS.warning_max,
    )

    risk_display = f"{risk:.1f}/100" if risk is not None else "—"
    badge = render_badge(status)
    ts = format_timestamp(row.get("timestamp"))

    st.markdown(
        f"""
        <div class="sf-panel" style="border-left:3px solid {color};margin-bottom:0.65rem;">
            <div class="sf-panel-title" style="margin-bottom:0.5rem;">
                <span class="sf-mono" style="font-size:0.9rem;font-weight:700;color:var(--sf-text-primary);">
                    {escape_html(row.get('machine_id'))}
                </span>
                {badge}
            </div>
            <div class="sf-meta-grid">
                <div>
                    <div class="sf-meta-label">Temp</div>
                    <div class="sf-mono" style="font-weight:700;color:{get_status_color(t_status)};">{f'{temp:.1f} °C' if temp is not None else '—'}</div>
                </div>
                <div>
                    <div class="sf-meta-label">Vibration</div>
                    <div class="sf-mono" style="font-weight:700;color:{get_status_color(v_status)};">{f'{vib:.2f} mm/s' if vib is not None else '—'}</div>
                </div>
                <div>
                    <div class="sf-meta-label">RPM</div>
                    <div class="sf-mono" style="font-weight:700;color:{get_status_color(r_status)};">{f'{rpm:.0f}' if rpm is not None else '—'}</div>
                </div>
                <div>
                    <div class="sf-meta-label">Risk</div>
                    <div class="sf-mono" style="font-weight:700;color:var(--sf-text-primary);">{escape_html(risk_display)}</div>
                </div>
            </div>
            <div style="font-size:0.71rem;color:var(--sf-text-muted);margin-top:0.5rem;">
                Last reading: {escape_html(ts)}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
