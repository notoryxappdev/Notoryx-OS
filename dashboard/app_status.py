"""Which NOTORYX applications are installed on this system, and whether they run."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class AppSpec:
    id: str
    name: str
    install_path: str
    unit: str | None


APPS = (
    AppSpec("ops", "NOTORYX Ops", "/opt/notoryx/ops/venv", "notoryx-ops-demo.service"),
    AppSpec("gateway", "NOTORYX Gateway", "/opt/notoryx/gateway/venv", "notoryx-gateway.service"),
)


def _systemctl(unit: str) -> dict:
    """Return enabled and active state for a unit. Never raises."""
    def ask(verb: str) -> str:
        try:
            out = subprocess.run(["systemctl", verb, unit], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return "unknown"
        return out.stdout.strip() or "unknown"
    return {"enabled": ask("is-enabled"), "active": ask("is-active")}


def app_status(root: str | Path = "/", unit_state: Callable[[str], dict] = _systemctl, apps=APPS) -> list[dict]:
    root = Path(root)
    result = []
    for app in apps:
        installed = (root / app.install_path.lstrip("/")).exists()
        unit_file = None
        if app.unit:
            for d in ("etc/systemd/system", "lib/systemd/system", "usr/lib/systemd/system"):
                if (root / d / app.unit).exists():
                    unit_file = f"/{d}/{app.unit}"
                    break
        state = unit_state(app.unit) if (installed and unit_file) else {"enabled": "n/a", "active": "n/a"}
        if not installed:
            status = "not_installed"
        elif state["active"] == "active":
            status = "running"
        else:
            status = "installed"
        result.append({
            "id": app.id,
            "name": app.name,
            "status": status,
            "install_path": app.install_path,
            "unit": app.unit,
            "unit_file": unit_file,
            **state,
        })
    return result
