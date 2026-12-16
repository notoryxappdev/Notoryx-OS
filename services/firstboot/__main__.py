"""NOTORYX OS setup.

    python3 -m services.firstboot boot      run the first boot steps (notoryx-firstboot.service)
    sudo notoryx-setup                      interactive checklist: add an SSH key, set the dashboard password
    notoryx-setup --status [--json]         show the checklist and exit
    notoryx-setup --motd                    one short reminder for the login message, only while setup is unfinished
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from dashboard.auth import MIN_LENGTH, hash_password, write_record
from services.firstboot import core


def _ask(prompt: str, read=input) -> str:
    try:
        return read(prompt).strip()
    except EOFError:
        return ""


def add_key_interactive(root: Path, read=input, out=sys.stdout) -> bool:
    account = core.find_operator(root)
    if account is None:
        print("No operator account yet, so there is nowhere to put a key.", file=out)
        return False
    print(f"Paste your PUBLIC key for {account.name} (one line, from a .pub file), then press Enter:", file=out)
    line = _ask("> ", read)
    if core.looks_private(line):
        print("That is a PRIVATE key. Never paste it anywhere; use the .pub file.", file=out)
        return False
    keys, _ = core.parse_public_keys(line)
    if not keys:
        print("That does not look like an SSH public key (it should start with ssh-ed25519 or similar).", file=out)
        return False
    added = core.add_authorized_keys(root, account, keys)
    print("Key added." if added else "That key was already there.", file=out)
    return True


def set_password_interactive(root: Path, prompt=getpass.getpass, out=sys.stdout) -> bool:
    first = prompt(f"New dashboard password (at least {MIN_LENGTH} characters): ")
    if first != prompt("Repeat it: "):
        print("The passwords do not match.", file=out)
        return False
    try:
        write_record(root / core.AUTH_FILE, hash_password(first))
    except ValueError as exc:
        print(f"Not set: {exc}.", file=out)
        return False
    print("Dashboard password set.", file=out)
    return True


def interactive(root: Path, run: core.Runner, read=input, prompt=getpass.getpass, out=sys.stdout) -> int:
    print("NOTORYX OS setup\n", file=out)
    status = core.collect_status(root)
    if not status.ssh_keys:
        if _ask("Add an SSH public key now? [Y/n] ", read).lower() in ("", "y", "yes"):
            if add_key_interactive(root, read, out):
                core.enable_ssh(run, [])
    if not status.dashboard_password:
        if _ask("Set the dashboard password now? [Y/n] ", read).lower() in ("", "y", "yes"):
            if set_password_interactive(root, prompt, out):
                run(["systemctl", "try-restart", "notoryx-dashboard.service"])
    status = core.collect_status(root)
    core.publish_status(root, status)
    print("\n" + core.render_text(status), file=out, end="")
    return 0 if status.complete else 1


def main(argv=None, root: Path = Path("/"), run: core.Runner = core._system_runner,
         read=input, prompt=getpass.getpass, out=sys.stdout) -> int:
    parser = argparse.ArgumentParser(prog="notoryx-setup", description="NOTORYX OS setup checklist.")
    parser.add_argument("command", nargs="?", choices=["boot"], help=argparse.SUPPRESS)
    parser.add_argument("--status", action="store_true", help="show the checklist and exit")
    parser.add_argument("--json", action="store_true", help="with --status, print JSON")
    parser.add_argument("--motd", action="store_true", help="short reminder while setup is unfinished")
    args = parser.parse_args(argv)

    if args.command == "boot":
        core.run_boot(root, run)
        return 0
    if args.motd:
        try:
            doc = json.loads((root / core.STATUS_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if not doc.get("complete"):
            print("NOTORYX OS setup is not finished. Run: sudo notoryx-setup", file=out)
        return 0
    if args.status:
        status = core.collect_status(root)
        if args.json:
            print(json.dumps(status.to_dict(), indent=2), file=out)
        else:
            print(core.render_text(status), file=out, end="")
        return 0 if status.complete else 1
    if os.geteuid() != 0 and root == Path("/"):
        print("Run it with sudo: sudo notoryx-setup", file=sys.stderr)
        return 2
    return interactive(root, run, read, prompt, out)


if __name__ == "__main__":
    raise SystemExit(main())
