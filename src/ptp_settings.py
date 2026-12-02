"""Shared LinuxPTP configuration parsing for dashboard collectors."""

from pathlib import Path
import re


CONFIG = Path("/etc/gps-ptp.conf")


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
