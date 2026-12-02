#!/usr/bin/env python3
"""Publish read-only LinuxPTP telemetry for the unprivileged dashboard."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time


CONFIG = Path("/etc/gps-ptp.conf")
SYS_NET = Path("/sys/class/net")
RUNTIME = Path("/run/gps-ptp-status")
MANAGEMENT_SOCKET = Path("/run/gps-ptp/read-only")


def command(*args):
    try:
        return subprocess.check_output(args, timeout=3, text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""


def read_settings(config):
    options = {}
    interface = None
    for raw in config.splitlines():
        line = raw.partition("#")[0].strip()
        port = re.fullmatch(r"\[([a-zA-Z0-9][a-zA-Z0-9_.-]{0,14})\]", line)
        if port and port[1] != "global":
            interface = port[1]
        fields = line.split()
        if len(fields) == 2:
            options[fields[0]] = fields[1]
    return interface, options


def read_fields(output):
    fields = {}
    for line in output.splitlines():
        entry = line.split()
        if len(entry) == 2:
            fields[entry[0]] = entry[1]
    return fields


def integer(text):
    return int(text) if text and text.isascii() and text.isdecimal() else None


def collect():
    try:
        config = CONFIG.read_text(encoding="utf-8")
    except OSError:
        config = ""
    interface, options = read_settings(config)
    link = None
    if interface:
        try:
            carrier = (SYS_NET / interface / "carrier").read_text().strip()
            link = {"0": False, "1": True}.get(carrier)
        except OSError:
            pass

    state = command(
        "/usr/bin/systemctl", "show", "gps-ptp.service", "--property=ActiveState", "--value"
    ).strip() or None
    domain = integer(options.get("domainNumber", "0"))
    fields = {}
    if state == "active" and domain is not None and MANAGEMENT_SOCKET.is_socket():
        fields = read_fields(command(
            "/usr/sbin/pmc", "-u", "-b", "0", "-d", str(domain), "-s", str(MANAGEMENT_SOCKET),
            "-i", str(RUNTIME / "pmc"), "--ptp_minor_version", options.get("ptp_minor_version", "1"),
            "GET PORT_DATA_SET", "GET PARENT_DATA_SET", "GET PORT_STATS_NP",
        ))

    return {
        "available": True,
        "sampled_monotonic": time.monotonic(),
        "service": state,
        "interface": interface,
        "link": link,
        "transport": options.get("network_transport"),
        "delay": options.get("delay_mechanism"),
        "domain": domain if config else None,
        "timestamping": options.get("time_stamping"),
        "port_state": fields.get("portState"),
        "grandmaster": fields.get("grandmasterIdentity"),
        "sync_sent": integer(fields.get("tx_Sync")),
        "announce_sent": integer(fields.get("tx_Announce")),
        "delay_requests": integer(fields.get("rx_Delay_Req")),
    }


def write_status(status):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=RUNTIME, prefix=".status-", delete=False
    ) as output:
        temporary = Path(output.name)
        try:
            json.dump(status, output, allow_nan=False)
            output.close()
            temporary.chmod(0o644)
            os.replace(temporary, RUNTIME / "status.json")
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    write_status(collect())
