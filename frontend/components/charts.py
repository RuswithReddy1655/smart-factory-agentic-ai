"""Interactive Plotly charts styled for the enterprise dark/light SCADA dashboard."""

from __future__ import annotations

import math
from typing import Any

import pandas as pd
import plotly.graph_objects as go

from backend.config import RPM_THRESHOLDS, TEMPERATURE_THRESHOLDS, VIBRATION_THRESHOLDS
from frontend.components.theme import get_active_theme, get_theme_tokens
from frontend.utils.formatting import COLORS, get_status_color


def _base_layout() -> dict[str, Any]:
    t = get_theme_tokens()
    return {
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": t["plot_bg"],
        "font": {
            "color": t["text_secondary"],
            "family": "Inter, -apple-system, BlinkMacSystemFont, sans-serif",
            "size": 12,
        },
        "margin": {"l": 46, "r": 20, "t": 40, "b": 42},
        "hovermode": "x unified",
        "xaxis": {
            "gridcolor": t["grid_line"],
            "linecolor": t["axis_line"],
            "zerolinecolor": t["grid_line"],
        },
        "yaxis": {
            "gridcolor": t["grid_line"],
            "linecolor": t["axis_line"],
            "zerolinecolor": t["grid_line"],
        },
    }


def _apply_base(fig: go.Figure, title: str = "", height: int = 290) -> go.Figure:
    t = get_theme_tokens()
    layout = {**_base_layout(), "height": height}
    if title:
        layout["title"] = {
            "text": title,
            "font": {"size": 13.5, "color": t["text_primary"]},
            "x": 0.01,
            "xanchor": "left",
        }
    fig.update_layout(**layout)
    return fig


def create_health_gauge(score: float | None, title: str = "Overall Factory Health") -> go.Figure:
    """Create a semicircular gauge for factory health (0-100)."""
    t = get_theme_tokens()
    val = 0.0 if score is None else float(score)
    bar_color = (
        COLORS["normal"]
        if val >= 70
        else COLORS["warning"]
        if val >= 40
        else COLORS["critical"]
    )
    if score is None:
        bar_color = t["text_muted"]

    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=val,
            number={
                "suffix": "%" if score is not None else "",
                "font": {"size": 34, "color": t["text_primary"]},
            },
            title={"text": title, "font": {"size": 13, "color": t["text_secondary"]}},
            gauge={
                "axis": {"range": [0, 100], "tickwidth": 1, "tickcolor": t["text_muted"]},
                "bar": {"color": bar_color, "thickness": 0.30},
                "bgcolor": t["plot_bg"],
                "borderwidth": 1,
                "bordercolor": t["border"],
                "steps": [
                    {"range": [0, 40], "color": "rgba(239, 68, 68, 0.14)"},
                    {"range": [40, 70], "color": "rgba(245, 158, 11, 0.14)"},
                    {"range": [70, 100], "color": "rgba(16, 185, 129, 0.14)"},
                ],
            },
        )
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        margin={"l": 18, "r": 18, "t": 42, "b": 10},
        height=238,
        font={"color": t["text_secondary"]},
    )
    return fig


def create_risk_gauge(score: float | None, risk_level: str | None = None) -> go.Figure:
    """Create a failure risk gauge (0-100) matching backend PredictiveAgent bands."""
    t = get_theme_tokens()
    val = 0.0 if score is None else float(score)
    bar_color = get_status_color(risk_level) if risk_level else (
        COLORS["critical"] if val >= 80 else "#fb923c" if val >= 60 else COLORS["warning"] if val >= 30 else COLORS["normal"]
    )
    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=val,
            number={"suffix": "/100", "font": {"size": 30, "color": t["text_primary"]}},
            title={"text": "Equipment Failure Risk Score", "font": {"size": 13, "color": t["text_secondary"]}},
            gauge={
                "axis": {"range": [0, 100], "tickcolor": t["text_muted"]},
                "bar": {"color": bar_color, "thickness": 0.32},
                "bgcolor": t["plot_bg"],
                "borderwidth": 1,
                "bordercolor": t["border"],
                "steps": [
                    {"range": [0, 30], "color": "rgba(16, 185, 129, 0.14)"},
                    {"range": [30, 60], "color": "rgba(245, 158, 11, 0.14)"},
                    {"range": [60, 80], "color": "rgba(251, 146, 60, 0.17)"},
                    {"range": [80, 100], "color": "rgba(239, 68, 68, 0.18)"},
                ],
            },
        )
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        margin={"l": 18, "r": 18, "t": 42, "b": 12},
        height=242,
        font={"color": t["text_secondary"]},
    )
    return fig


def create_health_distribution_donut(operational: int, warning: int, critical: int) -> go.Figure:
    """Create a donut chart of machine health states without overlapping zero-slice labels."""
    t = get_theme_tokens()
    total = operational + warning + critical
    raw_items = [
        ("Normal", operational, COLORS["normal"]),
        ("Warning", warning, COLORS["warning"]),
        ("Critical", critical, COLORS["critical"]),
    ]
    non_zero = [(lbl, val, col) for lbl, val, col in raw_items if val > 0]

    if not non_zero:
        labels = ["No Data"]
        values = [1]
        colors = [t["border"]]
        center_text = f"<b>0</b><br><span style='font-size:11px;color:{t['text_muted']}'>Machines</span>"
        text_mode = "none"
    else:
        labels = [item[0] for item in non_zero]
        values = [item[1] for item in non_zero]
        colors = [item[2] for item in non_zero]
        unit = "Machine" if total == 1 else "Machines"
        center_text = f"<b>{total}</b><br><span style='font-size:11px;color:{t['text_muted']}'>{unit}</span>"
        text_mode = "percent" if len(non_zero) > 1 else "none"

    fig = go.Figure(
        go.Pie(
            labels=labels,
            values=values,
            hole=0.66,
            sort=False,
            marker={"colors": colors, "line": {"color": t["bg_surface"], "width": 2}},
            textinfo=text_mode,
            textposition="inside",
            insidetextorientation="horizontal",
            textfont={"color": "#ffffff", "size": 12},
            hovertemplate="<b>%{label}</b><br>Machines: %{value} (%{percent})<extra></extra>",
        )
    )
    legend_summary = (
        f"Normal: {operational}  •  Warning: {warning}  •  Critical: {critical}"
        if total > 0
        else "No valid machine data"
    )
    fig.update_layout(
        title={
            "text": "Machine Health Distribution",
            "font": {"size": 13.5, "color": t["text_primary"]},
            "x": 0.01,
            "xanchor": "left",
        },
        annotations=[
            {
                "text": center_text,
                "x": 0.5,
                "y": 0.5,
                "font": {"size": 21, "color": t["text_primary"]},
                "showarrow": False,
            },
            {
                "text": legend_summary,
                "x": 0.5,
                "y": -0.14,
                "xref": "paper",
                "yref": "paper",
                "font": {"size": 11, "color": t["text_secondary"]},
                "showarrow": False,
            },
        ],
        paper_bgcolor="rgba(0,0,0,0)",
        margin={"l": 14, "r": 14, "t": 42, "b": 40},
        height=238,
        showlegend=False,
    )
    return fig


def create_sensor_trend_chart(
    df: pd.DataFrame,
    metric: str,
    title: str,
    unit: str,
    line_color: str,
    warning_max: float | None = None,
    critical_max: float | None = None,
    warning_min: float | None = None,
    critical_min: float | None = None,
    height: int = 270,
) -> go.Figure:
    """Create an interactive trend line chart with threshold reference lines."""
    t = get_theme_tokens()
    ordered = df.sort_values("timestamp_dt", ascending=True) if "timestamp_dt" in df.columns else df
    fig = go.Figure()

    if not ordered.empty:
        fig.add_trace(
            go.Scatter(
                x=ordered["timestamp_dt"],
                y=ordered[metric],
                mode="lines+markers",
                name=f"{metric.title()} ({unit})",
                line={"color": line_color, "width": 2.3},
                marker={"size": 5.5, "color": line_color, "line": {"color": t["bg_surface"], "width": 1}},
                hovertemplate=f"%{{x|%Y-%m-%d %H:%M:%S}}<br><b>%{{y:.2f}} {unit}</b><extra></extra>",
            )
        )

    if warning_max is not None:
        fig.add_hline(
            y=warning_max,
            line_dash="dash",
            line_color=COLORS["warning"],
            line_width=1.3,
            annotation_text=f"Warn {warning_max}",
            annotation_position="top right",
            annotation_font_color=COLORS["warning"],
        )
    if critical_max is not None:
        fig.add_hline(
            y=critical_max,
            line_dash="dot",
            line_color=COLORS["critical"],
            line_width=1.5,
            annotation_text=f"Crit {critical_max}",
            annotation_position="top right",
            annotation_font_color=COLORS["critical"],
        )
    if warning_min is not None and warning_min > 0:
        fig.add_hline(
            y=warning_min,
            line_dash="dash",
            line_color=COLORS["warning"],
            line_width=1.1,
            annotation_text=f"Low Warn {warning_min}",
            annotation_position="bottom right",
            annotation_font_color=COLORS["warning"],
        )
    if critical_min is not None and critical_min > 0:
        fig.add_hline(
            y=critical_min,
            line_dash="dot",
            line_color=COLORS["critical"],
            line_width=1.3,
            annotation_text=f"Low Crit {critical_min}",
            annotation_position="bottom right",
            annotation_font_color=COLORS["critical"],
        )

    fig.update_yaxes(title_text=unit)
    fig.update_xaxes(title_text="Timestamp (UTC)")
    return _apply_base(fig, title=title, height=height)


def create_risk_history_chart(df: pd.DataFrame) -> go.Figure:
    """Plot risk score history over time with backend risk zone bands."""
    t = get_theme_tokens()
    ordered = df.sort_values("timestamp_dt", ascending=True) if "timestamp_dt" in df.columns else df
    fig = go.Figure()

    if not ordered.empty:
        point_colors = [get_status_color(str(lvl)) for lvl in ordered["risk_level"]]
        fig.add_trace(
            go.Scatter(
                x=ordered["timestamp_dt"],
                y=ordered["risk_score"],
                mode="lines+markers",
                name="Risk Score",
                line={"color": COLORS["accent_cyan"] if get_active_theme() == "dark" else "#0284c7", "width": 2.3},
                marker={"size": 7.5, "color": point_colors, "line": {"color": t["bg_surface"], "width": 1.2}},
                customdata=ordered["risk_level"],
                hovertemplate="%{x|%Y-%m-%d %H:%M:%S}<br>Risk: <b>%{y:.2f}/100</b> (%{customdata})<extra></extra>",
            )
        )

    fig.add_hline(y=30, line_dash="dash", line_color=COLORS["warning"], line_width=1.1, annotation_text="Medium (30)")
    fig.add_hline(y=60, line_dash="dash", line_color="#fb923c", line_width=1.1, annotation_text="High (60)")
    fig.add_hline(y=80, line_dash="dot", line_color=COLORS["critical"], line_width=1.4, annotation_text="Critical (80)")
    fig.update_yaxes(range=[0, 105], title_text="Risk Score")
    fig.update_xaxes(title_text="Timestamp (UTC)")
    return _apply_base(fig, title="Equipment Failure Risk History", height=292)


def create_risk_breakdown_chart(breakdown: dict[str, Any]) -> go.Figure:
    """Horizontal bar chart displaying transparent predictive score contributions."""
    t = get_theme_tokens()
    labels_map = {
        "temperature": "Temperature (max 40)",
        "vibration": "Vibration (max 35)",
        "rpm": "RPM (max 20)",
        "compound_anomalies": "Compound Bonus (max 10)",
    }
    colors_map = {
        "temperature": "#f97316",
        "vibration": "#0891b2" if get_active_theme() == "light" else "#22d3ee",
        "rpm": "#2563eb",
        "compound_anomalies": "#ef4444",
    }
    keys = ["temperature", "vibration", "rpm", "compound_anomalies"]
    y_labels = [labels_map[k] for k in keys]
    x_vals = [float(breakdown.get(k, 0.0)) for k in keys]
    bar_colors = [colors_map[k] for k in keys]

    fig = go.Figure(
        go.Bar(
            x=x_vals,
            y=y_labels,
            orientation="h",
            marker={"color": bar_colors, "line": {"color": t["bg_surface"], "width": 1}},
            text=[f"{v:.2f}" for v in x_vals],
            textposition="outside",
            textfont={"color": t["text_primary"]},
            hovertemplate="%{y}: <b>%{x:.2f} pts</b><extra></extra>",
        )
    )
    fig.update_xaxes(range=[0, 46], title_text="Score Contribution (pts)")
    fig.update_yaxes(autorange="reversed")
    fig = _apply_base(fig, title="Rule-Based Risk Score Breakdown", height=245)
    fig.update_layout(margin={"l": 162, "r": 36, "t": 40, "b": 40}, hovermode="closest")
    return fig


def create_action_status_chart(executions_df: pd.DataFrame) -> go.Figure:
    """Donut distribution of execution statuses."""
    t = get_theme_tokens()
    if executions_df.empty:
        return create_health_distribution_donut(0, 0, 0)

    counts = executions_df["status"].value_counts()
    order = ["pending_approval", "approved_and_executed", "executed", "rejected"]
    labels, values, colors = [], [], []
    pretty = {
        "pending_approval": "Pending Approval",
        "approved_and_executed": "Approved & Executed",
        "executed": "Auto-Executed",
        "rejected": "Rejected",
    }
    for key in order:
        cnt = int(counts.get(key, 0))
        if cnt > 0:
            labels.append(pretty[key])
            values.append(cnt)
            colors.append(get_status_color(key))

    fig = go.Figure(
        go.Pie(
            labels=labels,
            values=values,
            hole=0.62,
            sort=False,
            marker={"colors": colors, "line": {"color": t["bg_surface"], "width": 2}},
            textinfo="percent" if len(labels) > 1 else "value",
            textposition="inside",
            insidetextorientation="horizontal",
            textfont={"color": "#ffffff", "size": 12},
            hovertemplate="<b>%{label}</b><br>Actions: %{value} (%{percent})<extra></extra>",
        )
    )
    fig.update_layout(
        title={"text": "Action Execution Status Distribution", "font": {"size": 13.5, "color": t["text_primary"]}, "x": 0.01},
        paper_bgcolor="rgba(0,0,0,0)",
        margin={"l": 14, "r": 14, "t": 42, "b": 16},
        height=280,
        legend={"orientation": "h", "y": -0.08, "x": 0.5, "xanchor": "center", "font": {"color": t["text_secondary"]}},
    )
    return fig


def create_priority_bar_chart(executions_df: pd.DataFrame) -> go.Figure:
    """Bar chart of action counts by priority."""
    t = get_theme_tokens()
    order = ["low", "medium", "high", "critical"]
    counts = executions_df["priority"].value_counts() if not executions_df.empty else {}
    vals = [int(counts.get(k, 0)) for k in order]
    fig = go.Figure(
        go.Bar(
            x=[k.title() for k in order],
            y=vals,
            marker={"color": [get_status_color(k) for k in order]},
            text=vals,
            textposition="outside",
            textfont={"color": t["text_primary"]},
        )
    )
    fig.update_yaxes(title_text="Actions", dtick=1 if max(vals, default=0) < 12 else None)
    fig = _apply_base(fig, title="Actions by Priority Level", height=280)
    fig.update_layout(hovermode="closest")
    return fig


def create_factory_floor_layout_figure(
    status_df: pd.DataFrame,
    selected_machine: str | None = None,
) -> go.Figure:
    """Create a 2D Plotly factory floor layout mapping every valid tracked asset."""
    t = get_theme_tokens()
    is_light = get_active_theme() == "light"
    fig = go.Figure()

    # Factory bay outer boundary & aisles
    fig.add_shape(
        type="rect",
        x0=0.2, y0=0.2, x1=9.8, y1=5.6,
        fillcolor="rgba(241,245,249,0.9)" if is_light else "rgba(12,22,38,0.85)",
        line={"color": t["border_strong"], "width": 1.6},
        layer="below",
    )
    # Central logistics aisle
    fig.add_shape(
        type="rect",
        x0=0.5, y0=2.55, x1=9.5, y1=3.25,
        fillcolor="rgba(203,213,225,0.45)" if is_light else "rgba(30,48,74,0.45)",
        line={"color": t["grid_line"], "width": 1, "dash": "dash"},
        layer="below",
    )

    annotations: list[dict[str, Any]] = [
        {"x": 5.0, "y": 5.32, "text": "<b>PRODUCTION BAY A — 2D DIGITAL TWIN FLOOR MAP</b>", "showarrow": False, "font": {"size": 11.5, "color": t["text_primary"]}},
        {"x": 5.0, "y": 2.9, "text": "MATERIAL HANDLING & SAFETY CORRIDOR", "showarrow": False, "font": {"size": 9.5, "color": t["text_muted"]}},
    ]

    if status_df is None or status_df.empty:
        annotations.append(
            {"x": 5.0, "y": 4.0, "text": "No tracked machines yet — run a simulation to populate the floor map.", "showarrow": False, "font": {"size": 12, "color": t["text_secondary"]}}
        )
    else:
        n = len(status_df)
        cols = min(max(math.ceil(n / 2), 2), 4)
        top_count = math.ceil(n / 2)
        rows = [
            (status_df.iloc[:top_count], 4.18),
            (status_df.iloc[top_count:], 1.50),
        ]
        xs, ys, colors, texts, hovers, custom_ids = [], [], [], [], [], []
        for row_df, y_center in rows:
            if row_df.empty:
                continue
            count = len(row_df)
            span = 8.0
            start_x = 5.0 - span / 2.0
            step = span / max(count, 1)
            for idx, (_, mrow) in enumerate(row_df.iterrows()):
                x_center = start_x + step * (idx + 0.5)
                mid = str(mrow["machine_id"])
                mstat = str(mrow.get("status") or "normal")
                mcol = get_status_color(mstat)
                is_sel = mid == selected_machine
                temp = mrow.get("temperature")
                vib = mrow.get("vibration")
                rpm = mrow.get("rpm")
                risk = mrow.get("risk_score")

                # Machine footprint rectangle
                bw = min(0.88, step * 0.36)
                bh = 0.62
                fig.add_shape(
                    type="rect",
                    x0=x_center - bw, y0=y_center - bh,
                    x1=x_center + bw, y1=y_center + bh,
                    fillcolor=f"{mcol}{'26' if is_sel else '14'}",
                    line={"color": COLORS["accent_blue"] if is_sel else mcol, "width": 3.0 if is_sel else 1.8},
                )
                xs.append(x_center)
                ys.append(y_center)
                colors.append(mcol)
                texts.append(mid)
                custom_ids.append(mid)
                risk_txt = f"{float(risk):.1f}/100" if risk is not None else "—"
                hovers.append(
                    f"<b>{mid}</b><br>"
                    f"Status: {mstat.upper()}<br>"
                    f"Temp: {float(temp):.1f} °C<br>"
                    f"Vib: {float(vib):.2f} mm/s<br>"
                    f"RPM: {float(rpm):.0f}<br>"
                    f"Risk: {risk_txt}"
                )
                annotations.append({
                    "x": x_center,
                    "y": y_center - bh - 0.22,
                    "text": f"<b>{mid}</b><br><span style='color:{mcol};font-size:10px;'>{mstat.upper()}</span>",
                    "showarrow": False,
                    "font": {"size": 10.5, "color": t["text_primary"]},
                })

        fig.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="markers+text",
                marker={
                    "size": 18,
                    "color": colors,
                    "line": {"color": "#ffffff", "width": 2},
                },
                text=["" for _ in texts],
                customdata=custom_ids,
                hovertext=hovers,
                hovertemplate="%{hovertext}<extra></extra>",
                showlegend=False,
            )
        )

    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis={"range": [0.0, 10.0], "visible": False},
        yaxis={"range": [0.0, 5.8], "visible": False},
        annotations=annotations,
        margin={"l": 6, "r": 6, "t": 6, "b": 6},
        height=320,
        hovermode="closest",
        clickmode="event+select",
    )
    return fig


def create_cnc_digital_twin_figure(
    machine_id: str,
    overall_status: str,
    temperature: float | None,
    vibration: float | None,
    rpm: float | None,
    temp_status: str,
    vib_status: str,
    rpm_status: str,
    risk_score: float | None,
) -> go.Figure:
    """Create an interactive 2D schematic Digital Twin visualization of a CNC mill."""
    t = get_theme_tokens()
    is_light = get_active_theme() == "light"
    overall_color = get_status_color(overall_status)
    t_color = get_status_color(temp_status)
    v_color = get_status_color(vib_status)
    r_color = get_status_color(rpm_status)
    cyan = "#0891b2" if is_light else COLORS["accent_cyan"]
    callout_bg = "#ffffff" if is_light else "#111c2e"

    fig = go.Figure()

    # Blueprint frame
    fig.add_shape(
        type="rect",
        x0=0.4, y0=0.4, x1=9.6, y1=6.1,
        fillcolor="rgba(241,245,249,0.9)" if is_light else "rgba(12, 22, 38, 0.85)",
        line={"color": t["border_strong"], "width": 1.5},
        layer="below",
    )
    # Machine base bed
    fig.add_shape(
        type="rect",
        x0=2.2, y0=0.9, x1=7.8, y1=1.65,
        fillcolor="#cbd5e1" if is_light else "#172a45",
        line={"color": v_color, "width": 2.6 if vib_status != "normal" else 1.8},
    )
    for px in (2.45, 4.9, 7.35):
        fig.add_shape(type="rect", x0=px, y0=0.68, x1=px + 0.35, y1=0.9, fillcolor="#94a3b8" if is_light else "#264062", line={"color": v_color, "width": 1.5})

    # Rear vertical column
    fig.add_shape(
        type="rect",
        x0=3.9, y0=1.65, x1=6.1, y1=4.85,
        fillcolor="#e2e8f0" if is_light else "#11223b",
        line={"color": overall_color, "width": 2.0},
    )
    # Worktable + workpiece
    fig.add_shape(type="rect", x0=3.0, y0=1.65, x1=7.0, y1=2.12, fillcolor="#bae6fd" if is_light else "#1e3a5f", line={"color": cyan, "width": 1.5})
    fig.add_shape(type="rect", x0=4.25, y0=2.12, x1=5.75, y1=2.65, fillcolor="#64748b" if is_light else "#334155", line={"color": "#94a3b8", "width": 1.4})

    # Spindle housing (Temperature)
    fig.add_shape(type="rect", x0=4.15, y0=3.55, x1=5.85, y1=4.7, fillcolor=f"{t_color}2e", line={"color": t_color, "width": 2.8})
    # Drive motor (RPM)
    fig.add_shape(type="rect", x0=4.45, y0=4.7, x1=5.55, y1=5.45, fillcolor=f"{r_color}2e", line={"color": r_color, "width": 2.6})
    # Spindle shaft + cutter
    fig.add_shape(type="rect", x0=4.86, y0=2.92, x1=5.14, y1=3.55, fillcolor="#64748b" if is_light else "#94a3b8", line={"color": r_color, "width": 2})
    fig.add_shape(type="path", path="M 4.91 2.92 L 5.09 2.92 L 5.0 2.65 Z", fillcolor=t_color, line={"color": t_color, "width": 1})

    # Coolant loop
    fig.add_shape(type="rect", x0=1.15, y0=1.05, x1=1.95, y1=2.8, fillcolor="#e0f2fe" if is_light else "#0d2b45", line={"color": cyan, "width": 1.5})
    fig.add_shape(type="line", x0=1.55, y0=2.8, x1=1.55, y1=4.1, line={"color": cyan, "width": 2, "dash": "dot"})
    fig.add_shape(type="line", x0=1.55, y0=4.1, x1=4.15, y1=4.1, line={"color": cyan, "width": 2, "dash": "dot"})

    # Active anomaly rings
    if temp_status != "normal":
        fig.add_shape(type="circle", x0=4.0, y0=3.4, x1=6.0, y1=4.85, fillcolor="rgba(0,0,0,0)", line={"color": t_color, "width": 2, "dash": "dash"})
    if vib_status != "normal":
        fig.add_shape(type="rect", x0=2.1, y0=0.82, x1=7.9, y1=1.73, fillcolor="rgba(0,0,0,0)", line={"color": v_color, "width": 1.8, "dash": "dash"})

    t_txt = f"{temperature:.2f} °C" if temperature is not None else "No data"
    v_txt = f"{vibration:.2f} mm/s" if vibration is not None else "No data"
    r_txt = f"{rpm:.1f} RPM" if rpm is not None else "No data"
    risk_txt = f"{risk_score:.2f}/100" if risk_score is not None else "—"

    hotspots = [
        (5.0, 4.12, t_color, "Thermal Sensor", f"Temperature: {t_txt}<br>Status: {temp_status.upper()}<br>Limit: ≤{TEMPERATURE_THRESHOLDS.normal_max}°C norm / ≤{TEMPERATURE_THRESHOLDS.warning_max}°C warn"),
        (5.0, 5.07, r_color, "Motor Drive / RPM", f"Speed: {r_txt}<br>Status: {rpm_status.upper()}<br>Band: {int(RPM_THRESHOLDS.normal_min)}–{int(RPM_THRESHOLDS.normal_max)} RPM norm"),
        (6.85, 1.28, v_color, "Bearing Accelerometer", f"Vibration: {v_txt}<br>Status: {vib_status.upper()}<br>Limit: ≤{VIBRATION_THRESHOLDS.normal_max} norm / ≤{VIBRATION_THRESHOLDS.warning_max} warn mm/s"),
        (1.55, 1.92, cyan, "Coolant Loop", "Simulated cooling loop<br>(OpenUSD node placeholder)"),
    ]
    fig.add_trace(
        go.Scatter(
            x=[h[0] for h in hotspots],
            y=[h[1] for h in hotspots],
            mode="markers",
            marker={"size": 16, "color": [h[2] for h in hotspots], "line": {"color": "#ffffff", "width": 2}},
            text=[h[3] for h in hotspots],
            hovertext=[h[4] for h in hotspots],
            hovertemplate="<b>%{text}</b><br>%{hovertext}<extra></extra>",
            showlegend=False,
        )
    )

    annotations = [
        {"x": 5.0, "y": 5.76, "text": f"<b>{machine_id}</b>  •  State: <span style='color:{overall_color}'>{overall_status.upper()}</span>  •  Risk: <b>{risk_txt}</b>", "showarrow": False, "font": {"size": 12.5, "color": t["text_primary"]}},
        {"x": 8.05, "y": 4.95, "ax": 5.55, "ay": 5.07, "text": f"<b>RPM DRIVE</b><br><span style='color:{r_color}'>{r_txt}</span> ({rpm_status.upper()})", "showarrow": True, "arrowhead": 2, "arrowcolor": r_color, "bgcolor": callout_bg, "bordercolor": r_color, "borderwidth": 1.3, "borderpad": 5, "font": {"size": 10.5, "color": t["text_primary"]}},
        {"x": 8.05, "y": 3.72, "ax": 5.85, "ay": 4.12, "text": f"<b>SPINDLE TEMP</b><br><span style='color:{t_color}'>{t_txt}</span> ({temp_status.upper()})", "showarrow": True, "arrowhead": 2, "arrowcolor": t_color, "bgcolor": callout_bg, "bordercolor": t_color, "borderwidth": 1.3, "borderpad": 5, "font": {"size": 10.5, "color": t["text_primary"]}},
        {"x": 8.05, "y": 2.05, "ax": 6.85, "ay": 1.28, "text": f"<b>VIBRATION</b><br><span style='color:{v_color}'>{v_txt}</span> ({vib_status.upper()})", "showarrow": True, "arrowhead": 2, "arrowcolor": v_color, "bgcolor": callout_bg, "bordercolor": v_color, "borderwidth": 1.3, "borderpad": 5, "font": {"size": 10.5, "color": t["text_primary"]}},
        {"x": 1.55, "y": 0.72, "text": "COOLANT<br>SYSTEM", "showarrow": False, "font": {"size": 9, "color": cyan}},
        {"x": 5.0, "y": 2.38, "text": "WORKPIECE", "showarrow": False, "font": {"size": 9.5, "color": t["text_primary"]}},
        {"x": 5.0, "y": 1.28, "text": "CNC MACHINE BASE / BED", "showarrow": False, "font": {"size": 9.5, "color": t["text_secondary"]}},
    ]

    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis={"range": [0.2, 9.8], "visible": False},
        yaxis={"range": [0.2, 6.25], "visible": False, "scaleanchor": "x", "scaleratio": 0.92},
        annotations=annotations,
        margin={"l": 6, "r": 6, "t": 10, "b": 6},
        height=405,
        hovermode="closest",
    )
    return fig
