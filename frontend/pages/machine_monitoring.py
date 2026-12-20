"""Machine Monitoring page with interactive telemetry trends and machine details."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from backend.config import RPM_THRESHOLDS, TEMPERATURE_THRESHOLDS, VIBRATION_THRESHOLDS
from frontend.components.alerts import render_alert_feed, render_simulator_panel
from frontend.components.charts import create_sensor_trend_chart
from frontend.components.machine_status import render_machine_card
from frontend.components.metric_cards import (
    render_empty_state,
    render_kpi_card,
    render_page_header,
)
from frontend.utils.api_client import FactoryAPIClient
from frontend.utils.database import DatabaseSnapshot, compute_machine_latest_status
from frontend.utils.formatting import (
    COLORS,
    classify_metric_status,
    escape_html,
    format_timestamp,
    get_status_color,
    render_badge,
)


def _filter_by_time_range(df: pd.DataFrame, selection: str) -> pd.DataFrame:
    if df.empty or selection == "All Time" or "timestamp_dt" not in df.columns:
        return df
    deltas = {
        "Last 15 Minutes": timedelta(minutes=15),
        "Last 1 Hour": timedelta(hours=1),
        "Last 24 Hours": timedelta(hours=24),
        "Last 7 Days": timedelta(days=7),
    }
    delta = deltas.get(selection)
    if delta is None:
        return df
    cutoff = datetime.now(timezone.utc) - delta
    return df[df["timestamp_dt"] >= cutoff].copy()


def render(
    snapshot: DatabaseSnapshot,
    api_client: FactoryAPIClient,
    demo_mode: bool = False,
) -> None:
    """Render live telemetry monitoring for stored machines."""
    render_page_header(
        title="Machine Monitoring",
        subtitle=(
            "Synthetic temperature, vibration, and RPM trends with active operating thresholds."
            if demo_mode
            else "Real-time temperature, vibration, and RPM trends with active thresholds from SQLite sensor_readings."
        ),
        eyebrow="TELEMETRY & SCADA",
        right_html=render_badge("warning", "DEMO MODE") if demo_mode else "",
    )

    if not snapshot.connected:
        st.error(f"Database unavailable: {snapshot.error}")
        return

    readings = snapshot.sensor_readings
    if readings.empty:
        render_empty_state(
            "No sensor readings available",
            "Simulate a machine reading below to start plotting temperature, vibration, and RPM telemetry.",
        )
        with st.container(border=True):
            render_simulator_panel(api_client, key_prefix="mon_empty_sim", demo_mode=demo_mode)
        return

    machine_ids = sorted(readings["machine_id"].dropna().unique().tolist())
    status_df = compute_machine_latest_status(snapshot)

    # Compact machine fleet status strip
    if not status_df.empty:
        st.markdown("#### Fleet Status Cards")
        cols = st.columns(min(len(status_df), 3))
        for idx, (_, mrow) in enumerate(status_df.iterrows()):
            with cols[idx % len(cols)]:
                render_machine_card(mrow.to_dict())

    # Filter bar inside a crisp container
    with st.container(border=True):
        fc1, fc2, fc3 = st.columns([1.8, 1.5, 1.2])
        with fc1:
            selected_machine = st.selectbox("Select Machine ID", options=machine_ids, key="mon_machine_select")
        with fc2:
            time_range = st.selectbox(
                "Time Range",
                options=["All Time", "Last 24 Hours", "Last 7 Days", "Last 1 Hour", "Last 15 Minutes"],
                key="mon_time_range",
            )
        with fc3:
            max_rows = st.slider("Max Points", min_value=5, max_value=200, value=50, step=5, key="mon_max_points")

    filtered = readings[readings["machine_id"] == selected_machine].copy()
    filtered = _filter_by_time_range(filtered, time_range).head(max_rows)

    if filtered.empty:
        st.warning(f"No readings for **{selected_machine}** in `{time_range}`. Try switching to **All Time**.")
    else:
        latest = filtered.iloc[0]
        latest_status = "normal"
        if not status_df.empty:
            match = status_df[status_df["machine_id"] == selected_machine]
            if not match.empty:
                latest_status = str(match.iloc[0]["status"])

        t_val = float(latest["temperature"])
        v_val = float(latest["vibration"])
        r_val = float(latest["rpm"])

        t_st = classify_metric_status(
            t_val, TEMPERATURE_THRESHOLDS.normal_min, TEMPERATURE_THRESHOLDS.normal_max,
            TEMPERATURE_THRESHOLDS.warning_min, TEMPERATURE_THRESHOLDS.warning_max,
        )
        v_st = classify_metric_status(
            v_val, VIBRATION_THRESHOLDS.normal_min, VIBRATION_THRESHOLDS.normal_max,
            VIBRATION_THRESHOLDS.warning_min, VIBRATION_THRESHOLDS.warning_max,
        )
        r_st = classify_metric_status(
            r_val, RPM_THRESHOLDS.normal_min, RPM_THRESHOLDS.normal_max,
            RPM_THRESHOLDS.warning_min, RPM_THRESHOLDS.warning_max,
        )

        st.markdown(
            f"<div style='margin:0.3rem 0 0.7rem 0;display:flex;align-items:center;gap:0.65rem;flex-wrap:wrap;'>"
            f"<span class='sf-mono' style='font-size:1.02rem;font-weight:700;color:var(--sf-text-primary);'>"
            f"{escape_html(selected_machine)}</span> {render_badge(latest_status)} "
            f"<span style='font-size:0.79rem;color:var(--sf-text-muted);'>"
            f"Latest: {escape_html(format_timestamp(latest['timestamp']))} • {len(filtered)} point(s)</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_kpi_card("Temperature", f"{t_val:.2f} °C", f"Norm ≤{TEMPERATURE_THRESHOLDS.normal_max}°C • Crit >{TEMPERATURE_THRESHOLDS.warning_max}°C", get_status_color(t_st), "🌡️")
        with k2:
            render_kpi_card("Vibration", f"{v_val:.2f} mm/s", f"Norm ≤{VIBRATION_THRESHOLDS.normal_max} • Crit >{VIBRATION_THRESHOLDS.warning_max} mm/s", get_status_color(v_st), "📳")
        with k3:
            render_kpi_card("Spindle Speed", f"{r_val:.1f} RPM", f"Band: {int(RPM_THRESHOLDS.normal_min)}–{int(RPM_THRESHOLDS.normal_max)} RPM", get_status_color(r_st), "⚙️")
        with k4:
            render_kpi_card("Machine State", latest_status.upper(), f"Scenario: {latest['scenario'] or 'inline'}", get_status_color(latest_status), "📡")

        st.markdown("<div style='height:0.6rem'></div>", unsafe_allow_html=True)

        # Trend charts inside proper bordered containers
        with st.container(border=True):
            st.plotly_chart(
                create_sensor_trend_chart(
                    filtered,
                    metric="temperature",
                    title="Temperature Trend (°C)",
                    unit="°C",
                    line_color="#f97316",
                    warning_max=TEMPERATURE_THRESHOLDS.normal_max,
                    critical_max=TEMPERATURE_THRESHOLDS.warning_max,
                    warning_min=TEMPERATURE_THRESHOLDS.normal_min,
                    critical_min=TEMPERATURE_THRESHOLDS.warning_min,
                ),
                width="stretch",
                key="mon_temp_chart",
            )

        ch1, ch2 = st.columns(2)
        with ch1:
            with st.container(border=True):
                st.plotly_chart(
                    create_sensor_trend_chart(
                        filtered,
                        metric="vibration",
                        title="Vibration Trend (mm/s)",
                        unit="mm/s",
                        line_color=COLORS["accent_cyan"],
                        warning_max=VIBRATION_THRESHOLDS.normal_max,
                        critical_max=VIBRATION_THRESHOLDS.warning_max,
                    ),
                    width="stretch",
                    key="mon_vib_chart",
                )
        with ch2:
            with st.container(border=True):
                st.plotly_chart(
                    create_sensor_trend_chart(
                        filtered,
                        metric="rpm",
                        title="RPM Trend",
                        unit="RPM",
                        line_color=COLORS["accent_blue"],
                        warning_max=RPM_THRESHOLDS.normal_max,
                        critical_max=RPM_THRESHOLDS.warning_max,
                        warning_min=RPM_THRESHOLDS.normal_min,
                        critical_min=RPM_THRESHOLDS.warning_min,
                    ),
                    width="stretch",
                    key="mon_rpm_chart",
                )

        # Machine-level critical alerts + reading history
        al_col, tbl_col = st.columns([0.95, 1.45])
        with al_col:
            st.markdown(f"#### Alerts for {selected_machine}")
            machine_anm = (
                snapshot.anomaly_reports[snapshot.anomaly_reports["machine_id"] == selected_machine]
                if not snapshot.anomaly_reports.empty
                else pd.DataFrame()
            )
            render_alert_feed(machine_anm, max_items=4)
        with tbl_col:
            st.markdown("#### Sensor Reading History")
            table_df = filtered[
                ["timestamp", "reading_id", "temperature", "vibration", "rpm", "scenario"]
            ].copy()
            table_df["timestamp"] = table_df["timestamp"].apply(format_timestamp)
            table_df.columns = ["Timestamp (UTC)", "Reading ID", "Temp (°C)", "Vib (mm/s)", "RPM", "Scenario"]
            st.dataframe(table_df, width="stretch", hide_index=True)

    st.markdown("---")
    with st.container(border=True):
        render_simulator_panel(
            api_client=api_client,
            default_machine_id=selected_machine,
            key_prefix="mon_sim",
            title="Simulate New Reading & Run Agents",
            compact=True,
            demo_mode=demo_mode,
        )
