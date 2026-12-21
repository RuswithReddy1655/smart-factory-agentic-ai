"""HTTP client wrapping the existing FastAPI Smart Factory backend."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests

DEFAULT_API_BASE_URL = "http://127.0.0.1:8000"


@dataclass
class APIResult:
    """Structured result returned by every API client call."""

    ok: bool
    status_code: int | None
    data: dict[str, Any] | None = None
    error: str | None = None


class FactoryAPIClient:
    """Thin client for the existing FastAPI endpoints with safe error handling."""

    def __init__(
        self,
        base_url: str = DEFAULT_API_BASE_URL,
        timeout: float = 10.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> APIResult:
        url = f"{self.base_url}{path}"
        try:
            response = requests.request(
                method=method,
                url=url,
                params=params,
                json=json_body,
                timeout=timeout if timeout is not None else self.timeout,
            )
        except requests.exceptions.ConnectionError:
            return APIResult(
                ok=False,
                status_code=None,
                error=f"Cannot reach FastAPI backend at {self.base_url}. Ensure Uvicorn is running.",
            )
        except requests.exceptions.Timeout:
            return APIResult(
                ok=False,
                status_code=None,
                error=f"Request to {url} timed out after {timeout or self.timeout:.1f}s.",
            )
        except requests.RequestException as exc:
            return APIResult(ok=False, status_code=None, error=str(exc))

        try:
            payload = response.json()
        except ValueError:
            payload = None

        if 200 <= response.status_code < 300:
            return APIResult(ok=True, status_code=response.status_code, data=payload)

        detail = None
        if isinstance(payload, dict):
            detail = payload.get("detail") or payload.get("error")
        error_msg = detail or response.text or f"HTTP {response.status_code}"
        return APIResult(
            ok=False,
            status_code=response.status_code,
            data=payload if isinstance(payload, dict) else None,
            error=str(error_msg),
        )

    def health(self, timeout: float = 2.0) -> APIResult:
        """GET /health with a fast timeout so stopped local backends never stall the UI."""
        return self._request("GET", "/health", timeout=timeout)

    def get_sensor_data(
        self,
        machine_id: str | None = None,
        limit: int = 50,
    ) -> APIResult:
        """GET /machine/sensor-data"""
        params: dict[str, Any] = {"limit": limit}
        if machine_id:
            params["machine_id"] = machine_id
        return self._request("GET", "/machine/sensor-data", params=params)

    def simulate_machine(
        self,
        machine_id: str,
        scenario: str,
        seed: int | None = None,
    ) -> APIResult:
        """POST /machine/simulate"""
        body: dict[str, Any] = {"machine_id": machine_id, "scenario": scenario}
        if seed is not None:
            body["seed"] = seed
        return self._request("POST", "/machine/simulate", json_body=body)

    def run_agents(
        self,
        machine_id: str = "CNC-MILL-01",
        scenario: str | None = None,
        reading_id: str | None = None,
        sensor_data: dict[str, float] | None = None,
        seed: int | None = None,
    ) -> APIResult:
        """POST /agents/run"""
        body: dict[str, Any] = {"machine_id": machine_id}
        if scenario is not None:
            body["scenario"] = scenario
        if reading_id is not None:
            body["reading_id"] = reading_id
        if sensor_data is not None:
            body["sensor_data"] = sensor_data
        if seed is not None:
            body["seed"] = seed
        return self._request("POST", "/agents/run", json_body=body)

    def approve_action(
        self,
        action_id: str,
        reviewer: str = "dashboard_operator",
        note: str = "Reviewed from Smart Factory Dashboard",
    ) -> APIResult:
        """POST /actions/{action_id}/approve"""
        return self._request(
            "POST",
            f"/actions/{action_id}/approve",
            json_body={"reviewer": reviewer, "note": note},
        )

    def reject_action(
        self,
        action_id: str,
        reviewer: str = "dashboard_operator",
        note: str = "Reviewed from Smart Factory Dashboard",
    ) -> APIResult:
        """POST /actions/{action_id}/reject"""
        return self._request(
            "POST",
            f"/actions/{action_id}/reject",
            json_body={"reviewer": reviewer, "note": note},
        )

    def get_ai_insights(
        self,
        *,
        machine_id: str | None = None,
        status: str | None = None,
        reading_id: str | None = None,
        limit: int = 50,
    ) -> APIResult:
        """GET /ai-insights"""
        params: dict[str, Any] = {"limit": limit}
        if machine_id:
            params["machine_id"] = machine_id
        if status:
            params["status"] = status
        if reading_id:
            params["reading_id"] = reading_id
        return self._request("GET", "/ai-insights", params=params)

    def get_ai_insight(self, insight_id: str) -> APIResult:
        """GET /ai-insights/{insight_id}"""
        return self._request("GET", f"/ai-insights/{insight_id}")

    def get_workflow_status(self) -> APIResult:
        """GET /workflow/status"""
        return self._request("GET", "/workflow/status", timeout=5.0)

    def trigger_workflow(
        self,
        *,
        machine_id: str = "CNC-MILL-01",
        scenario: str = "normal",
        include_ai_insights: bool | None = None,
    ) -> APIResult:
        """POST /workflow/trigger"""
        body: dict[str, Any] = {
            "machine_id": machine_id,
            "scenario": scenario,
        }
        if include_ai_insights is not None:
            body["include_ai_insights"] = include_ai_insights
        return self._request(
            "POST",
            "/workflow/trigger",
            json_body=body,
            timeout=22.0,
        )
