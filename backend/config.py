"""Centralized configuration, thresholds, and factory business rule constants."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "database" / "smart_factory.db"
APP_TITLE = "Smart Factory Agentic AI API"
APP_VERSION = "0.1.0"
DEFAULT_MACHINE_ID = "CNC-MILL-01"

DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_NVIDIA_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
DEFAULT_NVIDIA_TIMEOUT_SECONDS = 30.0
DEFAULT_NVIDIA_MAX_TOKENS = 3000
DEFAULT_NVIDIA_TEMPERATURE = 0.2

DEFAULT_N8N_HEALTH_URL = "http://127.0.0.1:5678/healthz"
DEFAULT_N8N_TIMEOUT_SECONDS = 15.0
DEFAULT_N8N_DUPLICATE_COOLDOWN_SECONDS = 3.0
DEFAULT_N8N_ALLOWED_RESUME_HOSTS = (
    "127.0.0.1",
    "localhost",
    "host.docker.internal",
    "n8n",
)


def _parse_host_list(value: str | None) -> tuple[str, ...]:
    if not value or not value.strip():
        return ()
    hosts = []
    for raw in value.split(","):
        cleaned = raw.strip().lower()
        if cleaned and cleaned not in hosts:
            hosts.append(cleaned)
    return tuple(hosts)


@dataclass(frozen=True)
class N8nConfig:
    """Secure server-side configuration for connecting FastAPI to n8n."""

    webhook_url: str
    health_url: str = DEFAULT_N8N_HEALTH_URL
    auth_token: str = ""
    timeout_seconds: float = DEFAULT_N8N_TIMEOUT_SECONDS
    duplicate_cooldown_seconds: float = DEFAULT_N8N_DUPLICATE_COOLDOWN_SECONDS
    resume_base_url: str = ""
    allowed_resume_hosts: tuple[str, ...] = DEFAULT_N8N_ALLOWED_RESUME_HOSTS

    @property
    def webhook_configured(self) -> bool:
        return bool(self.webhook_url and self.webhook_url.strip())

    def __repr__(self) -> str:
        """Never expose webhook URLs or optional auth tokens in logs/tracebacks."""
        return (
            f"N8nConfig(webhook_configured={self.webhook_configured!r}, "
            f"health_url={self.health_url!r}, "
            f"has_auth_token={bool(self.auth_token)!r}, "
            f"timeout_seconds={self.timeout_seconds!r}, "
            f"has_resume_base_url={bool(self.resume_base_url)!r}, "
            f"allowed_resume_hosts_count={len(self.allowed_resume_hosts)!r})"
        )


@dataclass(frozen=True)
class NvidiaConfig:
    """Secure runtime configuration for the advisory NVIDIA Nemotron service."""

    api_key: str
    base_url: str = DEFAULT_NVIDIA_BASE_URL
    model: str = DEFAULT_NVIDIA_MODEL
    enabled: bool = True
    timeout_seconds: float = DEFAULT_NVIDIA_TIMEOUT_SECONDS
    max_tokens: int = DEFAULT_NVIDIA_MAX_TOKENS
    temperature: float = DEFAULT_NVIDIA_TEMPERATURE

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def __repr__(self) -> str:
        """Prevent accidental secret exposure in logs or tracebacks."""
        return (
            f"NvidiaConfig(base_url={self.base_url!r}, model={self.model!r}, "
            f"enabled={self.enabled!r}, has_api_key={self.has_api_key!r}, "
            f"timeout_seconds={self.timeout_seconds!r}, max_tokens={self.max_tokens!r})"
        )


def _parse_bool(value: str | None, default: bool = True) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_float(value: str | None, default: float, allow_zero: bool = False) -> float:
    if value is None or not value.strip():
        return default
    try:
        parsed = float(value.strip())
        if allow_zero:
            return parsed if parsed >= 0 else default
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def _parse_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    try:
        parsed = int(value.strip())
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def load_nvidia_config(env_path: Path | None = None) -> NvidiaConfig:
    """Load NVIDIA configuration from environment / root .env without overriding shell vars."""
    load_dotenv(dotenv_path=env_path or (BASE_DIR / ".env"), override=False)
    return NvidiaConfig(
        api_key=os.getenv("NVIDIA_API_KEY", "").strip(),
        base_url=os.getenv("NVIDIA_BASE_URL", DEFAULT_NVIDIA_BASE_URL).strip()
        or DEFAULT_NVIDIA_BASE_URL,
        model=os.getenv("NVIDIA_MODEL", DEFAULT_NVIDIA_MODEL).strip()
        or DEFAULT_NVIDIA_MODEL,
        enabled=_parse_bool(os.getenv("NVIDIA_ENABLED"), default=True),
        timeout_seconds=_parse_float(
            os.getenv("NVIDIA_TIMEOUT_SECONDS"), DEFAULT_NVIDIA_TIMEOUT_SECONDS
        ),
        max_tokens=_parse_int(os.getenv("NVIDIA_MAX_TOKENS"), DEFAULT_NVIDIA_MAX_TOKENS),
        temperature=_parse_float(
            os.getenv("NVIDIA_TEMPERATURE"),
            DEFAULT_NVIDIA_TEMPERATURE,
            allow_zero=True,
        ),
    )


def load_n8n_config(env_path: Path | None = None) -> N8nConfig:
    """Load n8n webhook configuration from environment / root .env without overriding shell vars."""
    load_dotenv(dotenv_path=env_path or (BASE_DIR / ".env"), override=False)
    extra_hosts = _parse_host_list(os.getenv("N8N_ALLOWED_RESUME_HOSTS"))
    merged_hosts = tuple(dict.fromkeys((*DEFAULT_N8N_ALLOWED_RESUME_HOSTS, *extra_hosts)))
    return N8nConfig(
        webhook_url=os.getenv("N8N_WEBHOOK_URL", "").strip(),
        health_url=os.getenv("N8N_HEALTH_URL", DEFAULT_N8N_HEALTH_URL).strip()
        or DEFAULT_N8N_HEALTH_URL,
        auth_token=os.getenv("N8N_WEBHOOK_AUTH_TOKEN", "").strip(),
        timeout_seconds=_parse_float(
            os.getenv("N8N_TIMEOUT_SECONDS"), DEFAULT_N8N_TIMEOUT_SECONDS
        ),
        duplicate_cooldown_seconds=_parse_float(
            os.getenv("N8N_DUPLICATE_COOLDOWN_SECONDS"),
            DEFAULT_N8N_DUPLICATE_COOLDOWN_SECONDS,
            allow_zero=True,
        ),
        resume_base_url=os.getenv("N8N_RESUME_BASE_URL", "").strip(),
        allowed_resume_hosts=merged_hosts,
    )


@dataclass(frozen=True)
class MetricThresholds:
    """Operating thresholds for a single machine telemetry metric."""

    metric: str
    unit: str
    normal_min: float
    normal_max: float
    warning_min: float
    warning_max: float


TEMPERATURE_THRESHOLDS = MetricThresholds(
    metric="temperature",
    unit="°C",
    normal_min=20.0,
    normal_max=80.0,
    warning_min=10.0,
    warning_max=95.0,
)

VIBRATION_THRESHOLDS = MetricThresholds(
    metric="vibration",
    unit="mm/s",
    normal_min=0.0,
    normal_max=4.0,
    warning_min=0.0,
    warning_max=7.0,
)

RPM_THRESHOLDS = MetricThresholds(
    metric="rpm",
    unit="RPM",
    normal_min=1300.0,
    normal_max=1700.0,
    warning_min=1150.0,
    warning_max=1850.0,
)

RISK_BANDS = {
    "low": (0.0, 29.99),
    "medium": (30.0, 59.99),
    "high": (60.0, 79.99),
    "critical": (80.0, 100.0),
}
