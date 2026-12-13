import io
import json
import os
from pathlib import Path

import pytest

from dashboard.auth import load_record, verify_password
from services.firstboot import core
from services.firstboot.__main__ import main

KEY_A = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGq7cRk2b3l8Zbq0J5o3m9vV1aQ2s4x7d9e0f1a2b3c4 alice@laptop"
KEY_B = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIK9h3jL2m5n8p0q1r2s3t4u5v6w7x8y9z0A1B2C3D4E5 bob@phone"
PRIVATE = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----\n"
PASSWORD = "correct horse battery"


class Runs:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(cmd)
        return 0


def make_root(tmp_path: Path, *, accounts=(("pi", 1000, "!"), ("alice", 1001, "$y$hash")),
              dropin=True, boot=True) -> Path:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    passwd = ["root:x:0:0:root:/root:/bin/bash", "daemon:x:1:1::/usr/sbin:/usr/sbin/nologin",
              "nobody:x:65534:65534::/nonexistent:/usr/sbin/nologin"]
    shadow = ["root:*:1::::::"]
    for name, uid, pw in accounts:
        passwd.append(f"{name}:x:{uid}:{uid}::/home/{name}:/bin/bash")
        shadow.append(f"{name}:{pw}:1::::::")
        (root / "home" / name).mkdir(parents=True)
    (root / "etc/passwd").write_text("\n".join(passwd) + "\n")
    (root / "etc/shadow").write_text("\n".join(shadow) + "\n")
    if dropin:
        d = root / core.SSHD_DROPIN
        d.parent.mkdir(parents=True)
        d.write_text((Path(__file__).parents[1] / "config/sshd-notoryx.conf").read_text())
    if boot:
        (root / core.IMPORT_DIR).mkdir(parents=True)
    return root


# ---------------------------------------------------------------- operator ---

def test_operator_prefers_account_with_password(tmp_path):
    root = make_root(tmp_path)
    assert core.find_operator(root).name == "alice"


def test_operator_falls_back_to_lowest_uid(tmp_path):
    root = make_root(tmp_path, accounts=(("pi", 1000, "!"), ("bob", 1002, "*")))
    assert core.find_operator(root).name == "pi"


def test_no_operator_without_login_accounts(tmp_path):
    root = make_root(tmp_path, accounts=())
    assert core.find_operator(root) is None


# -------------------------------------------------------------------- keys ---

def test_parse_public_keys_accepts_plain_keys_only():
    text = "\n".join([KEY_A, "# a comment", "", 'command="rm -rf /" ' + KEY_B, "not a key", "ssh-dss AAAA"])
    keys, rejected = core.parse_public_keys(text)
    assert keys == [KEY_A]
    assert rejected == [4, 5, 6]


def test_private_key_detected():
    assert core.looks_private(PRIVATE)
    assert not core.looks_private(KEY_A)


def test_add_keys_creates_private_files_and_skips_duplicates(tmp_path):
    root = make_root(tmp_path)
    alice = core.find_operator(root)
    assert core.add_authorized_keys(root, alice, [KEY_A]) == 1
    # Same key with a different comment is still the same key.
    assert core.add_authorized_keys(root, alice, [KEY_A.rsplit(" ", 1)[0] + " other", KEY_B]) == 1
    ssh = root / "home/alice/.ssh"
    assert oct(ssh.stat().st_mode & 0o777) == "0o700"
    assert oct((ssh / "authorized_keys").stat().st_mode & 0o777) == "0o600"
    assert (ssh / "authorized_keys").read_text() == KEY_A + "\n" + KEY_B + "\n"


def test_add_keys_fixes_missing_final_newline(tmp_path):
    root = make_root(tmp_path)
    alice = core.find_operator(root)
    (root / "home/alice/.ssh").mkdir(mode=0o700)
    (root / "home/alice/.ssh/authorized_keys").write_text(KEY_A)
    core.add_authorized_keys(root, alice, [KEY_B])
    assert (root / "home/alice/.ssh/authorized_keys").read_text() == KEY_A + "\n" + KEY_B + "\n"


def test_add_keys_refuses_symlinked_ssh_dir(tmp_path):
    root = make_root(tmp_path)
    target = tmp_path / "elsewhere"
    target.mkdir()
    os.symlink(target, root / "home/alice/.ssh")
    with pytest.raises(OSError):
        core.add_authorized_keys(root, core.find_operator(root), [KEY_A])
    assert not (target / "authorized_keys").exists()


def test_add_keys_refuses_symlinked_authorized_keys(tmp_path):
    root = make_root(tmp_path)
    (root / "home/alice/.ssh").mkdir(mode=0o700)
    victim = tmp_path / "victim"
    victim.write_text("untouched\n")
    os.symlink(victim, root / "home/alice/.ssh/authorized_keys")
    with pytest.raises(OSError):
        core.add_authorized_keys(root, core.find_operator(root), [KEY_A])
    assert victim.read_text() == "untouched\n"


# ----------------------------------------------------------------- imports ---

def test_boot_imports_keys_and_turns_ssh_on(tmp_path):
    root = make_root(tmp_path)
    (root / core.KEYS_DROP).write_text(KEY_A + "\n")
    runs = Runs()
    status = core.run_boot(root, runs)
    assert (root / "home/alice/.ssh/authorized_keys").read_text() == KEY_A + "\n"
    assert not (root / core.KEYS_DROP).exists()
    assert ["systemctl", "enable", "ssh.service"] in runs.calls
    assert ["systemctl", "start", "--no-block", "ssh.service"] in runs.calls
    assert status.ssh_keys == 1
    assert any("Added 1 SSH key" in n for n in status.notes)


def test_boot_deletes_private_key_without_using_it(tmp_path):
    root = make_root(tmp_path)
    (root / core.KEYS_DROP).write_text(PRIVATE)
    runs = Runs()
    status = core.run_boot(root, runs)
    assert not (root / core.KEYS_DROP).exists()
    assert not (root / "home/alice/.ssh").exists()
    assert runs.calls == []
    assert any("PRIVATE key" in n for n in status.notes)


def test_boot_keeps_keys_until_an_operator_exists(tmp_path):
    root = make_root(tmp_path, accounts=())
    (root / core.KEYS_DROP).write_text(KEY_A + "\n")
    runs = Runs()
    status = core.run_boot(root, runs)
    assert (root / core.KEYS_DROP).exists()
    assert runs.calls == []
    assert any("Waiting for an operator" in n for n in status.notes)


def test_boot_sets_dashboard_password_and_deletes_file(tmp_path):
    root = make_root(tmp_path)
    (root / core.PASSWORD_DROP).write_text(PASSWORD + "\r\n")
    status = core.run_boot(root, Runs())
    assert not (root / core.PASSWORD_DROP).exists()
    assert verify_password(PASSWORD, load_record(root / core.AUTH_FILE))
    assert oct((root / core.AUTH_FILE).stat().st_mode & 0o777) == "0o600"
    assert status.dashboard_password


def test_boot_refuses_short_password_but_still_deletes_it(tmp_path):
    root = make_root(tmp_path)
    (root / core.PASSWORD_DROP).write_text("short\n")
    status = core.run_boot(root, Runs())
    assert not (root / core.PASSWORD_DROP).exists()
    assert load_record(root / core.AUTH_FILE) is None
    assert any("refused" in n for n in status.notes)


# ------------------------------------------------------------------ status ---

def test_status_is_published_everywhere(tmp_path):
    root = make_root(tmp_path)
    status = core.run_boot(root, Runs())
    assert not status.complete
    doc = json.loads((root / core.STATUS_JSON).read_text())
    assert doc["complete"] is False and doc["operator"] == "alice" and doc["ssh_key_only"] is True
    assert "NOT finished" in (root / core.ISSUE).read_text()
    # Written with CRLF so it reads well on Windows when the card is plugged in.
    assert "\r\n" in (root / core.STATUS_TXT).read_text(newline="")


def test_complete_when_key_password_and_key_only(tmp_path):
    root = make_root(tmp_path)
    (root / core.KEYS_DROP).write_text(KEY_A + "\n")
    (root / core.PASSWORD_DROP).write_text(PASSWORD)
    status = core.run_boot(root, Runs())
    assert status.complete
    assert "setup: complete" in (root / core.ISSUE).read_text()


def test_not_complete_without_key_only_rule(tmp_path):
    root = make_root(tmp_path, dropin=False)
    (root / core.KEYS_DROP).write_text(KEY_A + "\n")
    (root / core.PASSWORD_DROP).write_text(PASSWORD)
    assert not core.run_boot(root, Runs()).complete


def test_missing_boot_partition_does_not_stop_boot(tmp_path):
    root = make_root(tmp_path, boot=False)
    status = core.run_boot(root, Runs())
    assert (root / core.STATUS_JSON).exists()
    assert not status.complete


# --------------------------------------------------------------------- CLI ---

def test_motd_only_while_unfinished(tmp_path):
    root = make_root(tmp_path)
    core.run_boot(root, Runs())
    out = io.StringIO()
    main(["--motd"], root=root, out=out)
    assert "sudo notoryx-setup" in out.getvalue()

    (root / core.KEYS_DROP).write_text(KEY_A + "\n")
    (root / core.PASSWORD_DROP).write_text(PASSWORD)
    core.run_boot(root, Runs())
    out = io.StringIO()
    main(["--motd"], root=root, out=out)
    assert out.getvalue() == ""


def test_status_json_exit_code(tmp_path):
    root = make_root(tmp_path)
    out = io.StringIO()
    assert main(["--status", "--json"], root=root, out=out) == 1
    assert json.loads(out.getvalue())["complete"] is False


def test_interactive_adds_key_and_password(tmp_path):
    root = make_root(tmp_path)
    answers = iter(["", KEY_A, ""])
    passwords = iter([PASSWORD, PASSWORD])
    runs = Runs()
    out = io.StringIO()
    code = main([], root=root, run=runs, read=lambda _p: next(answers), prompt=lambda _p: next(passwords), out=out)
    assert code == 0
    assert KEY_A in (root / "home/alice/.ssh/authorized_keys").read_text()
    assert verify_password(PASSWORD, load_record(root / core.AUTH_FILE))
    assert ["systemctl", "enable", "ssh.service"] in runs.calls
    assert ["systemctl", "try-restart", "notoryx-dashboard.service"] in runs.calls
    assert "setup: complete" in out.getvalue()


def test_interactive_rejects_pasted_private_key(tmp_path):
    root = make_root(tmp_path)
    answers = iter(["y", PRIVATE.splitlines()[0], "n"])
    out = io.StringIO()
    code = main([], root=root, run=Runs(), read=lambda _p: next(answers), prompt=lambda _p: "", out=out)
    assert code == 1
    assert "PRIVATE key" in out.getvalue()
    assert not (root / "home/alice/.ssh").exists()
