from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "monitor.json"


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def load_env(path: Path | None = None) -> None:
    """Load KEY=VALUE lines into os.environ without overriding real env vars."""
    path = path or (ROOT / ".env.monitor")
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def email_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    e = dict(cfg["email"])
    e["smtp_host"] = os.getenv("SMTP_HOST", e.get("smtp_host", ""))
    e["smtp_port"] = int(os.getenv("SMTP_PORT", e.get("smtp_port", 465)))
    e["security"] = os.getenv("SMTP_SECURITY", e.get("security", "ssl")).lower()
    e["username"] = os.getenv("SMTP_USERNAME", "")
    e["password"] = os.getenv("SMTP_PASSWORD", "")
    e["proxy_host"] = os.getenv("SMTP_PROXY_HOST", "")
    e["proxy_port"] = int(os.getenv("SMTP_PROXY_PORT", "0") or 0)
    e["proxy_auth"] = os.getenv("SMTP_PROXY_AUTH", "none").lower()
    e["sender"] = os.getenv("SMTP_SENDER", e.get("sender") or e["username"])
    env_to = os.getenv("MONITOR_RECIPIENTS", "")
    if env_to:
        e["recipients"] = [x.strip() for x in env_to.split(",") if x.strip()]
    return e
