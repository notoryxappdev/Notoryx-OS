"""Assign USB radios to MeshCore or Meshtastic.

    notoryx-radio-assign list
    notoryx-radio-assign set /dev/serial/by-id/usb-... meshcore
    notoryx-radio-assign clear /dev/serial/by-id/usb-...

Changes take effect when the radio service restarts.
"""

from __future__ import annotations

import argparse
import os
import sys

from services.radio.contracts import UnsupportedProtocol
from services.radio.discover import discover
from services.radio.settings import AssignmentError, Assignments


def main(argv=None, out=None) -> int:
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="notoryx-radio-assign", description="Assign USB radios to a protocol.")
    parser.add_argument("--file", default=os.environ.get(
        "NOTORYX_RADIO_ASSIGNMENTS", "/var/lib/notoryx/radio-assignments.json"))
    parser.add_argument("--sys-root", default="/sys", help=argparse.SUPPRESS)
    parser.add_argument("--dev-root", default="/dev", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show detected radios and assignments")
    p_set = sub.add_parser("set", help="assign a device to a protocol")
    p_set.add_argument("device")
    p_set.add_argument("protocol", choices=["meshcore", "meshtastic"])
    p_clear = sub.add_parser("clear", help="remove a device's assignment")
    p_clear.add_argument("device")
    args = parser.parse_args(argv)

    try:
        store = Assignments(args.file)
        if args.command == "list":
            assigned = store.as_dict()
            seen = set()
            devices = discover(args.sys_root, args.dev_root)
            if not devices:
                print("no USB serial radios detected", file=out)
            for dev in devices:
                proto = assigned.get(dev.key) or assigned.get(dev.path) or "unassigned"
                seen.update({dev.key, dev.path})
                label = " ".join(x for x in (dev.manufacturer, dev.product) if x) or "unknown"
                print(f"{dev.key}  {proto}  ({label}, {dev.vendor_id}:{dev.product_id})", file=out)
            for key, proto in assigned.items():
                if key not in seen:
                    print(f"{key}  {proto}  (not connected)", file=out)
            return 0
        if args.command == "set":
            store.assign(args.device, args.protocol)
            store.save()
            print(f"{args.device} -> {args.protocol}. Restart notoryx-radio to apply.", file=out)
            return 0
        if store.unassign(args.device):
            store.save()
            print(f"cleared {args.device}. Restart notoryx-radio to apply.", file=out)
        else:
            print(f"{args.device} was not assigned", file=out)
        return 0
    except (AssignmentError, UnsupportedProtocol, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
