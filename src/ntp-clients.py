"""Publish a read-only snapshot of Chrony's external NTP clients."""

import csv
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


STATUS_FILE = Path("/run/gps-ntp-clients/status.json")


def parse_clients(output):
    clients = []
    for row in csv.reader(output.splitlines()):
        if not row:
            continue
        address = ipaddress.ip_address(row[0])
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        requests, dropped, last = map(int, (row[1], row[2], row[5]))
        if address.is_loopback or requests == 0:
            continue
        clients.append({
            "address": str(address),
            "requests": requests,
            "dropped": dropped,
            "last_seconds": None if last == 0xFFFFFFFF else last,
        })
    clients.sort(key=lambda client: (
        client["last_seconds"] is None, client["last_seconds"] or 0, client["address"]
    ))
    return clients


def main():
    output = subprocess.check_output(
        ["/usr/bin/chronyc", "-h", "/run/chrony/chronyd.sock", "-n", "-c", "clients"],
        text=True,
        timeout=4,
    )
    status = {"sampled_monotonic": time.monotonic(), "clients": parse_clients(output)}
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=STATUS_FILE.parent, delete=False
    ) as stream:
        staged = Path(stream.name)
        try:
            json.dump(status, stream, allow_nan=False)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            staged.replace(STATUS_FILE)
        finally:
            staged.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
