"""Set or clear the NOTORYX dashboard password.

    sudo notoryx-dashboard-passwd          set a new password
    sudo notoryx-dashboard-passwd --clear  remove it (dashboard locks)

Restart the dashboard afterwards: sudo systemctl restart notoryx-dashboard
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from dashboard.auth import MIN_LENGTH, hash_password, write_record

DEFAULT_FILE = "/etc/notoryx/dashboard-auth.json"


def main(argv=None, prompt=getpass.getpass, out=None) -> int:
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="notoryx-dashboard-passwd", description="Set the dashboard password.")
    parser.add_argument("--file", default=os.environ.get("NOTORYX_DASHBOARD_AUTH_FILE", DEFAULT_FILE))
    parser.add_argument("--clear", action="store_true", help="remove the password; the dashboard locks")
    args = parser.parse_args(argv)
    try:
        if args.clear:
            write_record(args.file, None)
            print("Dashboard password removed. Restart notoryx-dashboard to apply.", file=out)
            return 0
        first = prompt(f"New dashboard password (at least {MIN_LENGTH} characters): ")
        second = prompt("Repeat it: ")
        if first != second:
            print("error: the passwords do not match", file=sys.stderr)
            return 1
        write_record(args.file, hash_password(first))
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("Dashboard password set. Restart notoryx-dashboard to apply.", file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
