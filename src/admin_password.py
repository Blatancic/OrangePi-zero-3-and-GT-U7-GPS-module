"""Generate, verify, or replace the dashboard administrator password."""

from getpass import GetPassWarning, getpass
from hashlib import pbkdf2_hmac, sha256
from hmac import compare_digest
from pathlib import Path
import fcntl
import os
import re
import secrets
import subprocess
import sys
import tempfile
import warnings

CONFIG = Path("/etc/default/gps-dashboard-admin")
LOCK = Path("/run/lock/gps-dashboard-admin.lock")
VERIFIER_KEY = "GPS_DASHBOARD_ADMIN_VERIFIER"
LEGACY_KEY = "GPS_DASHBOARD_ADMIN_SHA256"
ROUNDS = 600_000
LEGACY_PATTERN = r"[0-9a-f]{64}"
VERIFIER_PATTERN = r"pbkdf2-sha256:[0-9a-f]{32}:[0-9a-f]{64}"


def admin_lock():
    lock = LOCK.open("a")
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
    except OSError:
        lock.close()
        raise
    return lock


def password_config(password):
    salt = secrets.token_bytes(16)
    digest = pbkdf2_hmac("sha256", password.encode("ascii"), salt, ROUNDS)
    return f"{VERIFIER_KEY}=pbkdf2-sha256:{salt.hex()}:{digest.hex()}\n"


def valid_config(content):
    return re.fullmatch(rf"(?:{VERIFIER_KEY}={VERIFIER_PATTERN}|{LEGACY_KEY}={LEGACY_PATTERN})\n?", content) is not None


def verify_password(password, verifier):
    if not re.fullmatch(r"[!-~]{1,128}", password):
        return False
    if re.fullmatch(LEGACY_PATTERN, verifier):
        return compare_digest(sha256(password.encode("ascii")).hexdigest(), verifier)
    if not re.fullmatch(VERIFIER_PATTERN, verifier):
        return False
    _, salt, expected = verifier.split(":")
    actual = pbkdf2_hmac("sha256", password.encode("ascii"), bytes.fromhex(salt), ROUNDS)
    return compare_digest(actual.hex(), expected)


def write_config(content):
    with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=CONFIG.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            staged.replace(CONFIG)
        finally:
            staged.unlink(missing_ok=True)


def main():
    if os.geteuid() != 0:
        sys.exit("Run this command as root or with sudo.")
    if not sys.stdin.isatty():
        sys.exit("Run this command from an interactive terminal.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            password = getpass("New dashboard password: ")
            if not re.fullmatch(r"[!-~]{16,128}", password):
                sys.exit("Use 16 to 128 printable ASCII characters without spaces.")
            if password != getpass("Repeat new password: "):
                sys.exit("The passwords did not match.")
        except (EOFError, KeyboardInterrupt, GetPassWarning):
            sys.exit("Password change cancelled.")
    try:
        with admin_lock():
            previous = CONFIG.read_text(encoding="ascii")
            write_config(password_config(password))
            try:
                subprocess.run(["systemctl", "restart", "gps-dashboard.service"], check=True, timeout=30)
                subprocess.run(["systemctl", "is-active", "--quiet", "gps-dashboard.service"], check=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                write_config(previous)
                subprocess.run(["systemctl", "restart", "gps-dashboard.service"], check=True, timeout=30)
                raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Could not change the dashboard password: {error}")
    print("Dashboard password changed. Unlock editing with the new password.")


if __name__ == "__main__":
    main()
