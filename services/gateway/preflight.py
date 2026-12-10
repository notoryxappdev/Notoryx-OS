"""Checks run before the packaged NOTORYX Gateway service starts.

    python -m services.gateway.preflight /etc/notoryx/gateway.toml

Gateway reads its own settings file, but on NOTORYX OS it shares USB radios
with the notoryx-radio service. Two programs reading one serial port both get
garbage, so a port assigned to notoryx-radio (with notoryx-radio-assign) is
refused here, whether or not that service is running right now.

Exit codes: 0 ok, 2 something to fix (each problem is printed on stderr).
"""

from __future__ import annotations

import argparse
import os
import sys
import tomllib
from pathlib import Path
from typing import Callable

from services.radio.settings import DEFAULT_PATH as ASSIGNMENTS_PATH
from services.radio.settings import AssignmentError, Assignments

DEFAULT_CONFIG = Path("/etc/notoryx/gateway.toml")


def check(config: str | Path, assignments: str | Path = ASSIGNMENTS_PATH,
          resolve: Callable[[str], str] = os.path.realpath) -> list[str]:
    """Return the problems that stop the packaged service from starting."""
    try:
        with open(config, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        return [f"{config} does not exist"]
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [f"{config} cannot be read: {exc}"]

    adapters = data.get("adapters", {})
    if not isinstance(adapters, dict):
        return ["[adapters] must be a table"]
    if not adapters:
        return [f"no radios configured: add an [adapters.meshcore] or [adapters.meshtastic] table to {config}"]

    try:
        assigned = Assignments(assignments).as_dict()
    except (AssignmentError, ValueError, OSError) as exc:
        return [f"cannot read radio assignments {assignments}: {exc}"]
    taken = {resolve(key): key for key in assigned}

    problems: list[str] = []
    used: dict[str, str] = {}
    for name, raw in sorted(adapters.items()):
        if not isinstance(raw, dict):
            problems.append(f"[adapters.{name}] must be a table")
            continue
        transport = raw.get("transport")
        if transport == "ble":
            problems.append(f"[adapters.{name}] Bluetooth is not supported by the packaged service yet; use serial or tcp")
            continue
        if transport != "serial":
            continue
        port = raw.get("port")
        if not isinstance(port, str) or not port.startswith("/dev/"):
            problems.append(f"[adapters.{name}] port must be a /dev path")
            continue
        real = resolve(port)
        if real in taken:
            problems.append(
                f"[adapters.{name}] {port} is assigned to notoryx-radio as {taken[real]}; "
                f"run 'sudo notoryx-radio-assign clear {taken[real]}' or pick another radio")
        if real in used:
            problems.append(f"[adapters.{name}] {port} is the same radio as [adapters.{used[real]}]")
        used[real] = name
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="notoryx-gateway-preflight",
                                     description="Check the Gateway settings file before the service starts.")
    parser.add_argument("config", nargs="?", default=str(DEFAULT_CONFIG))
    parser.add_argument("--assignments", default=os.environ.get("NOTORYX_RADIO_ASSIGNMENTS", str(ASSIGNMENTS_PATH)))
    args = parser.parse_args(argv)
    problems = check(args.config, args.assignments)
    for problem in problems:
        print(f"notoryx-gateway: {problem}", file=sys.stderr)
    if problems:
        return 2
    print("notoryx-gateway: preflight ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
