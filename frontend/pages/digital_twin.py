"""Digital Twin page with 2D factory floor map, interactive CNC schematic, and OpenUSD roadmap."""

from __future__ import annotations

import streamlit as st

from backend.config import RPM_THRESHOLDS, TEMPERATURE_THRESHOLDS, VIBRATION_THRESHOLDS
from frontend.components.alerts import render_simulator_panel
from frontend.components.charts import (
    create_cnc_digital_twin_figure,
    create_factory_floor_layout_figure,
)
from frontend.components.metric_cards import render_kpi_card, render_page_header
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


def render(
    snapshot: DatabaseSnapshot,
    api_client: FactoryAPIClient,
    demo_mode: bool = False,
) -> None:
    """Render 2D factory floor layout and simulated CNC Digital Twin synced to SQLite telemetry."""
    right_badges = render_badge("pending", "Omniverse 3D: Planned (Offline)")
    render_page_header(
        title="Digital Twin — 2D Factory Floor & CNC Asset",
        subtitle=(
            "Interactive 2D Plotly factory layout and machine schematic powered by synthetic demo telemetry."
            if demo_mode
            else "Interactive 2D Plotly factory layout and machine schematic driven by live SQLite telemetry."
        ),
        eyebrow="SIMULATED 2D DIGITAL TWIN",
        right_html=right_badges,
    )

    status_df = compute_machine_latest_status(snapshot) if snapshot.connected else None
    if status_df is None or status_df.empty:
        selected_machine = "CNC-MILL-01"
        overall_status = "unknown"
        temperature = vibration = rpm = risk_score = None
        last_ts = "No telemetry yet"
        anomaly_summary = "No telemetry stored in SQLite yet. Run a scenario below to animate the Digital Twin."
    else:
        machine_ids = status_df["machine_id"].tolist()
        selected_machine = st.selectbox("Select Digital Twin Asset", options=machine_ids, key="twin_machine_select")
        row = status_df[status_df["machine_id"] == selected_machine].iloc[0]
        overall_status = str(row["status"])
        temperature = float(row["temperature"])
        vibration = float(row["vibration"])
        rpm = float(row["rpm"])
        risk_score = float(row["risk_score"]) if row["risk_score"] is not None else None
        last_ts = format_timestamp(row["timestamp"])
        anomaly_summary = str(row["anomaly_summary"])

    # 2D Factory Floor Map showing every valid tracked machine
    with st.container(border=True):
        st.markdown(
            f"""
            <div class="sf-panel-title" style="margin-bottom:0.25rem;">
                <span>Factory Floor Layout (2D Live Asset Map)</span>
                <span style="font-size:0.72rem;color:var(--sf-text-muted);">
                    Selected: <span class="sf-mono" style="color:var(--sf-accent-cyan);">{escape_html(selected_machine)}</span>
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.plotly_chart(
            create_factory_floor_layout_figure(status_df, selected_machine=selected_machine),
            width="stretch",
            key="digital_twin_floor_map",
        )
        st.caption(
            (
                "Colors reflect each machine's latest synthetic sample status (green = normal, amber = warning, red = critical). "
                "Use the selector above to inspect an asset's 2D schematic below."
            )
            if demo_mode
            else (
                "Colors reflect each machine's latest status in SQLite (green = normal, amber = warning, red = critical). "
                "Use the selector above to inspect an asset's detailed 2D schematic below."
            )
        )

    t_status = classify_metric_status(
        temperature, TEMPERATURE_THRESHOLDS.normal_min, TEMPERATURE_THRESHOLDS.normal_max,
        TEMPERATURE_THRESHOLDS.warning_min, TEMPERATURE_THRESHOLDS.warning_max,
    )
    v_status = classify_metric_status(
        vibration, VIBRATION_THRESHOLDS.normal_min, VIBRATION_THRESHOLDS.normal_max,
        VIBRATION_THRESHOLDS.warning_min, VIBRATION_THRESHOLDS.warning_max,
    )
    r_status = classify_metric_status(
        rpm, RPM_THRESHOLDS.normal_min, RPM_THRESHOLDS.normal_max,
        RPM_THRESHOLDS.warning_min, RPM_THRESHOLDS.warning_max,
    )

    main_col, info_col = st.columns([1.65, 1.0])
    with main_col:
        with st.container(border=True):
            fig = create_cnc_digital_twin_figure(
                machine_id=selected_machine,
                overall_status=overall_status,
                temperature=temperature,
                vibration=vibration,
                rpm=rpm,
                temp_status=t_status,
                vib_status=v_status,
                rpm_status=r_status,
                risk_score=risk_score,
            )
            st.plotly_chart(fig, width="stretch", key="digital_twin_cnc")
            st.caption(
                "Hover over sensor nodes (Thermal, Motor RPM, Bearing Vibration, Coolant) "
                "to inspect live readings and operating limits. Simulated in Python/Plotly (2D)."
            )

    with info_col:
        st.markdown("#### Live Subsystem Telemetry")
        render_kpi_card("Operating State", overall_status.upper(), f"Updated: {last_ts}", get_status_color(overall_status), "🏭")
        st.markdown("<div style='height:0.42rem'></div>", unsafe_allow_html=True)
        render_kpi_card(
            "Spindle Temperature",
            f"{temperature:.2f} °C" if temperature is not None else "—",
            f"Status: {t_status.upper()} (≤{TEMPERATURE_THRESHOLDS.normal_max}°C norm)",
            get_status_color(t_status),
            "🌡️",
        )
        st.markdown("<div style='height:0.42rem'></div>", unsafe_allow_html=True)
        render_kpi_card(
            "Bearing Vibration",
            f"{vibration:.2f} mm/s" if vibration is not None else "—",
            f"Status: {v_status.upper()} (≤{VIBRATION_THRESHOLDS.normal_max} mm/s norm)",
            get_status_color(v_status),
            "📳",
        )
        st.markdown("<div style='height:0.42rem'></div>", unsafe_allow_html=True)
        render_kpi_card(
            "Drive Motor RPM",
            f"{rpm:.1f} RPM" if rpm is not None else "—",
            f"Status: {r_status.upper()} ({int(RPM_THRESHOLDS.normal_min)}–{int(RPM_THRESHOLDS.normal_max)} RPM)",
            get_status_color(r_status),
            "⚙️",
        )

    st.markdown(
        f"""
        <div class="sf-panel" style="border-left:3px solid {get_status_color(overall_status)};margin-top:0.3rem;">
            <div class="sf-panel-title">
                <span>Active Anomaly Highlight — <span class="sf-mono">{escape_html(selected_machine)}</span></span>
                {render_badge(overall_status)}
            </div>
            <div style="font-size:0.85rem;color:var(--sf-text-primary);">{escape_html(anomaly_summary)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        render_simulator_panel(
            api_client=api_client,
            default_machine_id=selected_machine,
            key_prefix="twin_sim",
            title="Drive Digital Twin State via Simulator",
            compact=True,
            demo_mode=demo_mode,
        )

    st.markdown(
        f"""
        <div class="sf-panel" style="border-left:3px solid {COLORS['accent_blue']};">
            <div class="sf-panel-title">
                <span>🔮 Planned OpenUSD &amp; NVIDIA Omniverse Integration Path</span>
                {render_badge("unknown", "Not Yet Connected")}
            </div>
            <div style="font-size:0.83rem;color:var(--sf-text-secondary);line-height:1.6;">
                This page intentionally provides a <strong>2D Python/Plotly digital twin</strong> driven by {'synthetic demonstration telemetry' if demo_mode else 'real SQLite data'}.
                No live NVIDIA Omniverse instance is connected. Future upgrade path:
                <ul style="margin:0.35rem 0 0 0;padding-left:1.2rem;">
                    <li><strong>OpenUSD Assets:</strong> Export CNC stages under <code>digital_twin/</code> with prim attributes for temperature, vibration, and RPM.</li>
                    <li><strong>Live Sync Bridge:</strong> Stream FastAPI / SQLite updates to Omniverse Kit / Nucleus.</li>
                    <li><strong>Material Alerts:</strong> Drive USD emissive status indicators from backend severity states.</li>
                </ul>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
