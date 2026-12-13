"""Secure first boot for NOTORYX OS.

SSH only accepts keys (see config/sshd-notoryx.conf). This module gets a key
onto the Pi without a password ever crossing the network, and keeps the
operator told what is still missing:

* Public keys in ``notoryx/authorized_keys`` on the boot partition are added
  to the operator account, then SSH is switched on. The file is removed. A
  private key put there by mistake is deleted unread.
* A password in ``notoryx/dashboard-password`` on the boot partition becomes
  the dashboard password (stored as a scrypt hash). The plain text file is
  always deleted, even when the password is refused.
* Setup status goes to /run/notoryx/setup-status.json, to the console login
  screen, and to ``notoryx-setup-status.txt`` on the boot partition, so it can
  be read by putting the card in any computer.

Every path is relative to ``root`` so tests can run against a fake tree.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from dashboard.auth import MIN_LENGTH, hash_password, load_record, write_record

BOOT = "boot/firmware"
IMPORT_DIR = f"{BOOT}/notoryx"
KEYS_DROP = f"{IMPORT_DIR}/authorized_keys"
PASSWORD_DROP = f"{IMPORT_DIR}/dashboard-password"
STATUS_TXT = f"{BOOT}/notoryx-setup-status.txt"
STATUS_JSON = "run/notoryx/setup-status.json"
ISSUE = "etc/issue.d/notoryx.issue"
AUTH_FILE = "etc/notoryx/dashboard-auth.json"
SSHD_DROPIN = "etc/ssh/sshd_config.d/10-notoryx.conf"
SSH_WANTS = ("etc/systemd/system/multi-user.target.wants/ssh.service",
             "etc/systemd/system/sshd.service")
FIREWALL_WANTS = "etc/systemd/system/sysinit.target.wants/nftables.service"

# Lines the SSH drop-in must contain for SSH to count as key only.
KEY_ONLY_LINES = ("PasswordAuthentication no", "KbdInteractiveAuthentication no",
                  "PermitRootLogin no", "PubkeyAuthentication yes")

KEY_TYPES = ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384",
             "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com",
             "sk-ecdsa-sha2-nistp256@openssh.com")
_KEY_RE = re.compile(r"^(?P<type>\S+) (?P<blob>[A-Za-z0-9+/]{40,}={0,3})(?: (?P<comment>[^\r\n]{0,200}))?$")
NOLOGIN_SHELLS = ("/usr/sbin/nologin", "/sbin/nologin", "/bin/false", "/usr/bin/false", "")

Runner = Callable[[list], int]


def _system_runner(cmd: list) -> int:
    return subprocess.run(cmd, check=False).returncode


# ---------------------------------------------------------------- operator ---

@dataclass
class Account:
    name: str
    uid: int
    gid: int
    home: str
    has_password: bool


def _read_shadow(root: Path) -> dict:
    try:
        lines = (root / "etc/shadow").read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    out = {}
    for line in lines:
        parts = line.split(":")
        if len(parts) >= 2:
            out[parts[0]] = parts[1]
    return out


def find_operator(root: Path) -> Account | None:
    """The person who runs this Pi: a login account with uid 1000 to 59999.

    An account with a usable password wins over one without (pi-gen leaves a
    locked ``pi`` account that Raspberry Pi Imager may replace). Ties go to the
    lowest uid.
    """
    try:
        lines = (root / "etc/passwd").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    shadow = _read_shadow(root)
    people = []
    for line in lines:
        parts = line.split(":")
        if len(parts) < 7:
            continue
        name, _, uid, gid, _, home, shell = parts[:7]
        try:
            uid_n, gid_n = int(uid), int(gid)
        except ValueError:
            continue
        if not 1000 <= uid_n <= 59999 or shell in NOLOGIN_SHELLS:
            continue
        pw = shadow.get(name, "")
        usable = bool(pw) and not pw.startswith(("!", "*"))
        people.append(Account(name, uid_n, gid_n, home, usable))
    if not people:
        return None
    people.sort(key=lambda a: (not a.has_password, a.uid))
    return people[0]


# -------------------------------------------------------------------- keys ---

def parse_public_keys(text: str) -> tuple[list, list]:
    """Return (valid key lines, rejected line numbers). Options are not allowed."""
    keys, rejected = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _KEY_RE.match(line)
        if not m or m.group("type") not in KEY_TYPES:
            rejected.append(n)
            continue
        keys.append(line)
    return keys, rejected


def looks_private(text: str) -> bool:
    return "PRIVATE KEY" in text or "PuTTY-User-Key-File" in text


def _home_dir(root: Path, account: Account) -> Path:
    return root / account.home.lstrip("/")


def read_authorized_keys(root: Path, account: Account | None) -> list:
    if account is None:
        return []
    path = _home_dir(root, account) / ".ssh" / "authorized_keys"
    try:
        if path.is_symlink():
            return []
        keys, _ = parse_public_keys(path.read_text(encoding="utf-8"))
    except OSError:
        return []
    return keys


def _chown(path: Path, account: Account) -> None:
    if os.geteuid() == 0:
        os.chown(path, account.uid, account.gid, follow_symlinks=False)


def add_authorized_keys(root: Path, account: Account, keys: Iterable[str]) -> int:
    """Append keys the account does not have yet. Returns how many were added.

    Refuses to follow symlinks anywhere under the home directory, because it
    runs as root and writes into a directory the user controls.
    """
    home = _home_dir(root, account)
    if not home.is_dir() or home.is_symlink():
        raise OSError(f"home directory {account.home} is missing or a symlink")
    ssh = home / ".ssh"
    if ssh.is_symlink():
        raise OSError(f"{ssh} is a symlink; refusing to write keys")
    if not ssh.exists():
        ssh.mkdir(mode=0o700)
        _chown(ssh, account)
    os.chmod(ssh, 0o700)
    existing = read_authorized_keys(root, account)
    have = {" ".join(k.split()[:2]) for k in existing}
    new = []
    for key in keys:
        ident = " ".join(key.split()[:2])
        if ident not in have:
            have.add(ident)
            new.append(key)
    path = ssh / "authorized_keys"
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(f"{path} is not a regular file")
        if new:
            body = "".join(k + "\n" for k in new)
            if info.st_size:
                with open(path, "rb") as fh:
                    fh.seek(-1, os.SEEK_END)
                    if fh.read(1) != b"\n":
                        body = "\n" + body
            os.write(fd, body.encode("utf-8"))
        os.fchmod(fd, 0o600)
        if os.geteuid() == 0:
            os.fchown(fd, account.uid, account.gid)
    finally:
        os.close(fd)
    return len(new)


# ------------------------------------------------------------------ status ---

@dataclass
class Status:
    operator: str | None
    ssh_keys: int
    ssh_key_only: bool
    ssh_enabled: bool
    dashboard_password: bool
    firewall_enabled: bool
    notes: list = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return bool(self.operator and self.ssh_keys and self.ssh_key_only and self.dashboard_password)

    def to_dict(self) -> dict:
        return {"schema": 1, **asdict(self), "complete": self.complete}


def ssh_key_only(root: Path) -> bool:
    try:
        lines = {" ".join(l.split()) for l in (root / SSHD_DROPIN).read_text(encoding="utf-8").splitlines()}
    except OSError:
        return False
    return all(want in lines for want in KEY_ONLY_LINES)


def ssh_enabled(root: Path) -> bool:
    return any((root / p).exists() or (root / p).is_symlink() for p in SSH_WANTS)


def collect_status(root: Path, notes: Iterable[str] = ()) -> Status:
    op = find_operator(root)
    return Status(
        operator=op.name if op else None,
        ssh_keys=len(read_authorized_keys(root, op)),
        ssh_key_only=ssh_key_only(root),
        ssh_enabled=ssh_enabled(root),
        dashboard_password=load_record(root / AUTH_FILE) is not None,
        firewall_enabled=(root / FIREWALL_WANTS).exists() or (root / FIREWALL_WANTS).is_symlink(),
        notes=list(notes),
    )


def checklist(status: Status) -> list:
    """(done, text) pairs, in the order the operator should fix them."""
    op = status.operator
    return [
        (bool(op), f"Operator account: {op}" if op else
         "Operator account: none. Set a user in Raspberry Pi Imager, or finish the console first boot wizard."),
        (status.ssh_key_only, "SSH accepts keys only, never passwords" if status.ssh_key_only else
         "SSH key-only rule is missing (/etc/ssh/sshd_config.d/10-notoryx.conf)"),
        (status.ssh_keys > 0, f"SSH key installed for {op} ({status.ssh_keys})" if status.ssh_keys else
         "No SSH key yet. Put your public key in notoryx/authorized_keys on the boot partition, or run sudo notoryx-setup"),
        (status.ssh_enabled, "SSH is on" if status.ssh_enabled else "SSH is off (it turns on when a key is added)"),
        (status.dashboard_password, "Dashboard password set" if status.dashboard_password else
         "No dashboard password. Run sudo notoryx-setup, or put one in notoryx/dashboard-password on the boot partition"),
        (status.firewall_enabled, "Firewall on" if status.firewall_enabled else "Firewall is not enabled at boot"),
    ]


def render_text(status: Status) -> str:
    head = "NOTORYX OS setup: complete" if status.complete else "NOTORYX OS setup: NOT finished"
    lines = [head, ""]
    lines += [f"[{'x' if ok else ' '}] {text}" for ok, text in checklist(status)]
    if status.notes:
        lines += ["", "Notes from the last boot:"] + [f"  * {n}" for n in status.notes]
    if not status.complete:
        lines += ["", "Help: /opt/notoryx/docs/FIRST-BOOT.md or https://github.com/notoryxappdev/Notoryx-OS"]
    return "\n".join(lines) + "\n"


def _write(path: Path, text: str, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def publish_status(root: Path, status: Status) -> None:
    _write(root / STATUS_JSON, json.dumps(status.to_dict(), indent=2) + "\n", 0o644)
    text = render_text(status)
    # getty expands backslash escapes in issue files.
    _write(root / ISSUE, text.replace("\\", "\\\\") + "\n", 0o644)
    if (root / BOOT).is_dir():
        try:
            _write(root / STATUS_TXT, text.replace("\n", "\r\n"), 0o644)
        except OSError:
            pass  # a read-only or missing boot partition must not stop boot


# ---------------------------------------------------------------- imports ---

def _remove(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def import_keys(root: Path, notes: list, run: Runner) -> None:
    drop = root / KEYS_DROP
    if not drop.is_file() or drop.is_symlink():
        return
    text = drop.read_text(encoding="utf-8", errors="replace")
    if looks_private(text):
        _remove(drop)
        notes.append("A PRIVATE key was found in notoryx/authorized_keys and deleted. Only put the .pub file "
                     "there. Treat that private key as exposed and make a new one.")
        return
    keys, rejected = parse_public_keys(text)
    if rejected:
        notes.append(f"Ignored lines {', '.join(map(str, rejected))} of notoryx/authorized_keys: not a plain public key.")
    account = find_operator(root)
    if account is None:
        notes.append("Waiting for an operator account before adding SSH keys; will try again next boot.")
        return
    if keys:
        try:
            added = add_authorized_keys(root, account, keys)
        except OSError as exc:
            notes.append(f"Could not add SSH keys for {account.name}: {exc}")
            return
        notes.append(f"Added {added} SSH key(s) for {account.name} from the boot partition.")
    _remove(drop)
    if read_authorized_keys(root, account):
        enable_ssh(run, notes)


def enable_ssh(run: Runner, notes: list) -> None:
    if run(["systemctl", "enable", "ssh.service"]) != 0:
        notes.append("Could not enable SSH (systemctl enable ssh.service failed).")
        return
    # --no-block: this service is ordered before ssh.service.
    run(["systemctl", "start", "--no-block", "ssh.service"])


def import_dashboard_password(root: Path, notes: list) -> None:
    drop = root / PASSWORD_DROP
    if not drop.is_file() or drop.is_symlink():
        return
    try:
        password = drop.read_text(encoding="utf-8").strip("\r\n")
    finally:
        _remove(drop)  # never leave a plain text password on the card
    if not password:
        notes.append("notoryx/dashboard-password was empty and has been deleted.")
        return
    try:
        write_record(root / AUTH_FILE, hash_password(password))
    except ValueError:
        notes.append(f"Dashboard password from the boot partition was refused: it must be at least "
                     f"{MIN_LENGTH} characters. The file has been deleted.")
        return
    notes.append("Dashboard password set from the boot partition; the file has been deleted.")


def run_boot(root: Path = Path("/"), run: Runner = _system_runner) -> Status:
    """What notoryx-firstboot.service does on every boot."""
    notes: list = []
    for step in (lambda: import_dashboard_password(root, notes), lambda: import_keys(root, notes, run)):
        try:
            step()
        except OSError as exc:
            notes.append(f"First boot step failed: {exc}")
    status = collect_status(root, notes)
    publish_status(root, status)
    return status
