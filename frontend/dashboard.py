"""Main entry point for the Smart Factory Agentic AI Streamlit Dashboard.

Run locally (Private Mode):
    source .venv/bin/activate
    streamlit run frontend/dashboard.py

Run in isolated Public Demo Mode (Streamlit Community Cloud safe — no DB/API/secrets):
    DEMO_MODE=true streamlit run frontend/dashboard.py
"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Ensure repository root is importable when launched via `streamlit run frontend/dashboard.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from backend.config import DEFAULT_DB_PATH
from frontend.components.sidebar import render_sidebar
from frontend.components.theme import inject_theme
from frontend.pages import (
    agent_intelligence,
    digital_twin,
    execution_history,
    human_approval,
    machine_monitoring,
    overview,
    predictive_maintenance,
    system_settings,
)
from frontend.utils.api_client import DEFAULT_API_BASE_URL, FactoryAPIClient
from frontend.utils.database import (
    FactoryDataLoader,
    filter_pending_executions,
    filter_valid_snapshot,
)
from frontend.utils.demo_data import (
    DemoAPIClient,
    get_session_demo_snapshot,
    is_demo_mode,
)


HEALTH_CACHE_TTL_SECONDS = 5.0


def _get_cached_health(api_client: FactoryAPIClient, api_base_url: str):
    """Cache local /health probes briefly to avoid redundant requests across widget reruns."""
    force_refresh = bool(st.session_state.pop("_force_health_refresh", False))
    cache = st.session_state.get("_health_cache")
    now = time.monotonic()
    if (
        not force_refresh
        and isinstance(cache, dict)
        and cache.get("url") == api_base_url
        and (now - float(cache.get("checked_at", 0.0))) < HEALTH_CACHE_TTL_SECONDS
    ):
        return cache["result"]
    result = api_client.health()
    st.session_state["_health_cache"] = {
        "url": api_base_url,
        "checked_at": now,
        "result": result,
    }
    return result


def main() -> None:
    demo_mode = is_demo_mode()

    st.set_page_config(
        page_title=(
            "Smart Factory Agentic AI | Public Demo"
            if demo_mode
            else "Smart Factory Agentic AI | Control Room"
        ),
        page_icon="⚡",
        layout="wide",
        initial_sidebar_state="auto",
    )

    inject_theme()

    if demo_mode:
        # Strict isolation: NEVER open SQLite or construct FactoryAPIClient in demo mode.
        api_base_url = "demo://public-sandbox"
        api_client = DemoAPIClient(base_url=api_base_url)
        backend_online = False
        health_data = None
        health_error = None
        raw_snapshot = get_session_demo_snapshot()
        snapshot = raw_snapshot
    else:
        api_base_url = st.session_state.get("api_base_url", DEFAULT_API_BASE_URL)
        api_client = FactoryAPIClient(base_url=api_base_url)
        data_loader = FactoryDataLoader(db_path=DEFAULT_DB_PATH)

        health_result = _get_cached_health(api_client, api_base_url)
        backend_online = health_result.ok
        health_data = health_result.data if health_result.ok else None
        health_error = health_result.error

        raw_snapshot = data_loader.load_snapshot()
        snapshot = filter_valid_snapshot(raw_snapshot)

    pending_count = (
        len(filter_pending_executions(snapshot.executions))
        if snapshot.connected
        else 0
    )
    last_refresh = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")

    page = render_sidebar(
        backend_online=backend_online,
        db_connected=snapshot.connected,
        pending_count=pending_count,
        last_refresh=last_refresh,
        api_url=api_base_url,
        demo_mode=demo_mode,
    )

    if demo_mode:
        st.info(
            "**PUBLIC DEMO MODE** — Synthetic Sample Data Only. "
            "Live backend, database, AI, n8n, and Slack actions are disabled."
        )

    if page == "overview":
        overview.render(snapshot=snapshot, api_client=api_client, demo_mode=demo_mode)
    elif page == "monitoring":
        machine_monitoring.render(snapshot=snapshot, api_client=api_client, demo_mode=demo_mode)
    elif page == "predictive":
        predictive_maintenance.render(snapshot=snapshot, demo_mode=demo_mode)
    elif page == "agents":
        agent_intelligence.render(snapshot=snapshot, api_client=api_client, demo_mode=demo_mode)
    elif page == "approval":
        human_approval.render(
            snapshot=snapshot,
            api_client=api_client,
            backend_online=backend_online,
            demo_mode=demo_mode,
        )
    elif page == "history":
        execution_history.render(snapshot=snapshot, demo_mode=demo_mode)
    elif page == "twin":
        digital_twin.render(snapshot=snapshot, api_client=api_client, demo_mode=demo_mode)
    elif page == "settings":
        system_settings.render(
            snapshot=snapshot,
            raw_snapshot=raw_snapshot,
            api_client=api_client,
            health_data=health_data,
            backend_online=backend_online,
            demo_mode=demo_mode,
        )
    else:
        overview.render(snapshot=snapshot, api_client=api_client, demo_mode=demo_mode)


if __name__ == "__main__":
    main()
