#!/usr/bin/env python3
"""Installér og kontrollér PTP-serveren til DietPi."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


UNIT = "gps-ptp.service"
UNIT_PATH = Path("/etc/systemd/system") / UNIT
CONFIG_PATH = Path("/etc/gps-ptp.conf")
READ_ONLY_SOCKET = "/run/gps-ptp/read-only"
SOFTWARE_CAPS = {"software-transmit", "software-receive", "software-system-clock"}
COMMAND_ENV = {**os.environ, "LC_ALL": "C"}


def command(*args, check=True, timeout=30):
    return subprocess.run(
        args, check=check, capture_output=True, text=True, timeout=timeout, env=COMMAND_ENV
    )


def interface_name(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", value) or value == "lo":
        raise argparse.ArgumentTypeError("Angiv et gyldigt Ethernet-interface, fx eth0.")
    return value


def domain_number(value):
    number = int(value)
    if not 0 <= number <= 127:
        raise argparse.ArgumentTypeError("Domænet skal være mellem 0 og 127.")
    return number


def render_config(interface, transport, domain):
    return f"""# GPS-PTP til DietPi. Chrony styrer systemuret.
[global]
time_stamping software
free_running 1
network_transport {transport}
delay_mechanism E2E
domainNumber {domain}
ptp_minor_version 0
twoStepFlag 1
clockClass 248
clockAccuracy 0xFE
timeSource 0xA0
udp_ttl 1
uds_address /run/gps-ptp/control
uds_file_mode 0600
uds_ro_address {READ_ONLY_SOCKET}
uds_ro_file_mode 0600

[{interface}]
serverOnly 1
"""


def check_link(interface, transport):
    device = Path("/sys/class/net") / interface
    if (device / "wireless").is_dir() or (device / "phy80211").exists():
        raise RuntimeError("PTP understøttes kun via den kablede Ethernet-port.")

    link, = json.loads(command("ip", "-j", "address", "show", "dev", interface).stdout)
    timestamping = command("ethtool", "-T", interface).stdout
    print(timestamping.rstrip())
    problems = []
    capabilities = {line.strip() for line in timestamping.splitlines()}
    if missing := SOFTWARE_CAPS - capabilities:
        problems.append("Tidsstempling mangler " + ", ".join(sorted(missing)) + ".")
    if not {"UP", "LOWER_UP", "MULTICAST"} <= set(link["flags"]):
        problems.append(f"{interface} skal være aktivt og have Ethernet-link.")
    if transport == "UDPv4" and not any(
        addr["family"] == "inet" for addr in link.get("addr_info", [])
    ):
        problems.append(f"UDPv4 kræver en IPv4-adresse på {interface}.")
    if problems:
        raise RuntimeError("\n".join(problems))


def pmc(domain, *requests):
    return command(
        "pmc", "-u", "-b", "0", "-d", str(domain), "-s", READ_ONLY_SOCKET, "--ptp_minor_version", "0",
        *("GET " + request for request in requests), timeout=5
    ).stdout


def wait_for_server(domain):
    deadline = time.monotonic() + 20
    last_reply = ""
    while time.monotonic() < deadline:
        if Path(READ_ONLY_SOCKET).is_socket():
            try:
                last_reply = pmc(domain, "PORT_DATA_SET")
            except subprocess.SubprocessError as err:
                last_reply = getattr(err, "stderr", None) or str(err)
            else:
                if re.search(r"^\s*portState\s+(?:MASTER|SERVER)\b", last_reply, re.MULTILINE):
                    return
        time.sleep(1)
    raise RuntimeError("ptp4l nåede ikke MASTER/SERVER.\n" + last_reply)


def install(args):
    if os.geteuid() != 0:
        raise RuntimeError("Installationen skal køres som root.")
    check_link(args.interface, args.transport)
    for binary in ("ptp4l", "pmc", "systemctl"):
        if not shutil.which(binary):
            raise RuntimeError(f"Mangler {binary}. Se pakkeinstallationen i README.md.")
    if command("systemctl", "is-active", "--quiet", "chrony.service", check=False).returncode:
        raise RuntimeError("Start Chrony, som leverer systemuret til PTP.")

    unit_source = Path(__file__).with_name(UNIT).read_text(encoding="utf-8")
    settings = render_config(args.interface, args.transport, args.domain)
    files = {CONFIG_PATH: settings, UNIT_PATH: unit_source}
    present = {path for path in files if path.exists() or path.is_symlink()}
    if present:
        if present == set(files) and all(
            not path.is_symlink() and path.read_text(encoding="utf-8") == data
            for path, data in files.items()
        ):
            print("Samme konfiguration er allerede installeret.")
            print(f"Kør systemctl start {UNIT} for at starte tjenesten.")
            return
        raise RuntimeError("Der findes allerede PTP-konfigurationsfiler. Se README.md.")
    if shutil.which("pgrep") and command("pgrep", "-x", "ptp4l", check=False).returncode == 0:
        raise RuntimeError("Der kører allerede en ptp4l-proces.")

    created = []
    tried_start = False
    try:
        for path, data in files.items():
            with path.open("x", encoding="utf-8") as file:
                created.append(path)
                file.write(data)
        command("systemctl", "daemon-reload")
        tried_start = True
        command("systemctl", "start", UNIT, timeout=60)
        wait_for_server(args.domain)
        command("systemctl", "enable", UNIT)
    except (OSError, RuntimeError, subprocess.SubprocessError, KeyboardInterrupt):
        if tried_start:
            log = command("journalctl", "--no-pager", "-u", UNIT, "-n", "15", check=False)
            print(log.stdout, file=sys.stderr, end="")
            command("systemctl", "disable", "--now", UNIT, check=False)
        for path in reversed(created):
            path.unlink()
        command("systemctl", "daemon-reload", check=False)
        raise
    print(f"PTP kører på {args.interface} med {args.transport}, E2E og domæne {args.domain}.")


def status():
    print(command("systemctl", "show", UNIT, "-p", "ActiveState", "-p", "SubState").stdout.strip())
    print(command("chronyc", "-n", "tracking", check=False).stdout.strip())
    config = CONFIG_PATH.read_text(encoding="utf-8")
    match = re.search(r"^domainNumber\s+(\d+)\s*$", config, re.MULTILINE)
    if not match:
        raise RuntimeError(f"Domænet mangler i {CONFIG_PATH}.")
    reply = pmc(int(match.group(1)), "PORT_DATA_SET", "PARENT_DATA_SET", "TIME_PROPERTIES_DATA_SET")
    if "RESPONSE MANAGEMENT" not in reply:
        raise RuntimeError("Ingen svar fra PTP. Se journalctl -u gps-ptp.service.")
    print(reply.rstrip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("check", "config", "install"):
        options = actions.add_parser(action)
        options.add_argument("--interface", type=interface_name, default="eth0")
        options.add_argument("--transport", choices=("UDPv4", "L2"), default="UDPv4")
        if action != "check":
            options.add_argument("--domain", type=domain_number, default=0)
    actions.add_parser("status")
    args = parser.parse_args()
    try:
        if args.action == "check":
            check_link(args.interface, args.transport)
            print("Interfacet er klar til PTP med software-tidsstempling.")
        elif args.action == "config":
            print(render_config(args.interface, args.transport, args.domain), end="")
        elif args.action == "install":
            install(args)
        else:
            status()
    except (OSError, RuntimeError, subprocess.SubprocessError) as err:
        print(getattr(err, "stderr", None) or err, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
