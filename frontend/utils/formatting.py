"""Color palette, badge helpers, and formatting utilities for the Smart Factory dashboard."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from typing import Any

# Industrial SCADA dark-navy theme palette
COLORS = {
    "bg_primary": "#07111f",
    "bg_sidebar": "#0a1628",
    "bg_panel": "#0f1d32",
    "bg_panel_alt": "#13233c",
    "border": "#1e3350",
    "border_bright": "#2c4c76",
    "accent_blue": "#2563eb",
    "accent_cyan": "#22d3ee",
    "normal": "#10b981",
    "warning": "#f59e0b",
    "critical": "#ef4444",
    "pending": "#38bdf8",
    "rejected": "#f43f5e",
    "executed": "#2dd4bf",
    "text_primary": "#e6edf7",
    "text_secondary": "#94a3b8",
    "text_muted": "#64748b",
}

STATUS_COLORS: dict[str, str] = {
    "normal": COLORS["normal"],
    "low": COLORS["normal"],
    "operational": COLORS["normal"],
    "warning": COLORS["warning"],
    "medium": COLORS["warning"],
    "high": "#fb923c",
    "critical": COLORS["critical"],
    "pending_approval": COLORS["pending"],
    "approved_and_executed": COLORS["normal"],
    "executed": COLORS["executed"],
    "rejected": COLORS["rejected"],
    "online": COLORS["normal"],
    "connected": COLORS["normal"],
    "offline": COLORS["critical"],
    "unavailable": COLORS["critical"],
    "unknown": COLORS["text_muted"],
    "success": COLORS["normal"],
    "skipped_normal": COLORS["text_secondary"],
    "disabled": COLORS["text_muted"],
    "missing_key": COLORS["warning"],
    "auth_error": COLORS["critical"],
    "rate_limited": COLORS["warning"],
    "timeout": COLORS["warning"],
    "connection_error": COLORS["critical"],
    "api_error": COLORS["critical"],
    "invalid_response": COLORS["warning"],
    "submitted": COLORS["accent_cyan"],
    "running": COLORS["accent_blue"],
    "completed": COLORS["normal"],
    "failed": COLORS["critical"],
    "ready": COLORS["normal"],
    "n8n_offline": COLORS["critical"],
    "not_configured": COLORS["warning"],
    "waiting_for_approval": COLORS["pending"],
    "unlinked": COLORS["text_muted"],
    "resumed_approved": COLORS["normal"],
    "resumed_rejected": COLORS["rejected"],
    "already_resumed": COLORS["warning"],
    "expired": COLORS["warning"],
    "sync_failed": COLORS["critical"],
}

STATUS_LABELS: dict[str, str] = {
    "normal": "Normal",
    "low": "Low Risk",
    "warning": "Warning",
    "medium": "Medium Risk",
    "high": "High Risk",
    "critical": "Critical",
    "pending_approval": "Pending Approval",
    "approved_and_executed": "Approved & Executed",
    "executed": "Executed",
    "rejected": "Rejected",
    "continue_monitoring": "Continue Monitoring",
    "schedule_maintenance": "Schedule Maintenance",
    "throttle_and_inspect": "Throttle & Inspect",
    "emergency_shutdown": "Emergency Shutdown",
    "success": "Success",
    "skipped_normal": "Skipped (Normal)",
    "disabled": "Disabled",
    "missing_key": "Missing Key",
    "auth_error": "Auth Error",
    "rate_limited": "Rate Limited",
    "timeout": "Timeout",
    "connection_error": "Connection Error",
    "api_error": "API Error",
    "invalid_response": "Invalid Response",
    "submitted": "Submitted",
    "running": "Running",
    "completed": "Completed",
    "failed": "Failed",
    "ready": "Ready",
    "n8n_offline": "n8n Offline",
    "not_configured": "Not Configured",
    "waiting_for_approval": "Waiting at Wait Node",
    "unlinked": "Not Linked to n8n",
    "resumed_approved": "n8n Resumed (Approved)",
    "resumed_rejected": "n8n Resumed (Rejected)",
    "already_resumed": "Already Resumed",
    "expired": "Wait Expired",
    "sync_failed": "n8n Sync Failed",
}


def escape_html(value: Any) -> str:
    """Safely escape text before embedding in HTML fragments."""
    return html.escape("" if value is None else str(value))


def get_status_color(status: str | None) -> str:
    if not status:
        return COLORS["text_muted"]
    return STATUS_COLORS.get(status.lower(), COLORS["text_secondary"])


def format_status_label(value: str | None) -> str:
    if not value:
        return "Unknown"
    return STATUS_LABELS.get(value.lower(), value.replace("_", " ").title())


def _rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def render_badge(status: str | None, label: str | None = None) -> str:
    """Return an HTML pill badge styled for the given operational status."""
    color = get_status_color(status)
    text = escape_html(label if label is not None else format_status_label(status))
    bg = _rgba(color, 0.12)
    border = _rgba(color, 0.38)
    return (
        f'<span class="sf-badge" style="color:{color};background:{bg};border-color:{border};">'
        f'<span class="sf-badge-dot" style="background:{color};"></span>'
        f'{text}</span>'
    )


def format_timestamp(value: Any, include_seconds: bool = True) -> str:
    """Format ISO timestamps or datetimes consistently for operator readability."""
    if value is None or value == "" or str(value) == "NaT":
        return "—"
    try:
        if isinstance(value, datetime):
            dt = value
        else:
            raw = str(value).replace("Z", "+00:00")
            dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        fmt = "%Y-%m-%d %H:%M:%S UTC" if include_seconds else "%Y-%m-%d %H:%M UTC"
        return dt.astimezone(timezone.utc).strftime(fmt)
    except Exception:
        return str(value)


def safe_json_loads(raw: Any, default: Any) -> Any:
    """Safely deserialize JSON strings stored in SQLite columns."""
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def classify_metric_status(
    value: float | None,
    normal_min: float,
    normal_max: float,
    warning_min: float,
    warning_max: float,
) -> str:
    """Classify a single telemetry value using backend thresholds."""
    if value is None:
        return "unknown"
    if value > warning_max or value < warning_min:
        return "critical"
    if value > normal_max or value < normal_min:
        return "warning"
    return "normal"


def short_id(identifier: str | None, length: int = 16) -> str:
    if not identifier:
        return "—"
    return identifier if len(identifier) <= length else f"{identifier[:length]}…"
