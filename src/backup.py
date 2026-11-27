import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


DEFAULT = "2.debian.pool.ntp.org"
SOURCES = Path("/etc/chrony/sources.d/dashboard-backup.sources")
GPS_CONFIG = Path("/etc/chrony/conf.d/gps-lan.conf")
SOCKET = "/run/gps-ntp-backup.sock"
PREFIX = "# dashboard-backup: "
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


def read_state():
    with SOURCES.open(encoding="ascii") as config:
        line = config.readline()
    if not line.startswith(PREFIX):
        raise ValueError("Reservelisten kunne ikke læses.")
    state = json.loads(line[len(PREFIX):])
    state.setdefault("preferred", "gps")
    return state


def server_address(raw):
    if not isinstance(raw, str):
        raise ValueError("Indtast et værtsnavn eller en IP-adresse.")
    name = raw.strip().lower().removesuffix(".")
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        labels = name.split(".")
        if not 0 < len(name) <= 253 or not all(LABEL.fullmatch(part) for part in labels):
            raise ValueError("Indtast et gyldigt værtsnavn eller en IP-adresse.") from None
        if all(part.isdigit() for part in labels) or name == "localhost" or name.endswith(".localhost"):
            raise ValueError("Vælg adressen på en anden NTP-server.") from None
        return name
    effective_address = getattr(address, "ipv4_mapped", None) or address
    if (effective_address.is_loopback or effective_address.is_multicast or effective_address.is_unspecified
            or getattr(address, "scope_id", None)
            or str(effective_address) in ("255.255.255.255", os.getenv("DASHBOARD_SERVER_IP"))):
        raise ValueError("Vælg adressen på en anden NTP-server.")
    return str(address)


def render_sources(state):
    selected = state["selected"]
    prefer = " prefer" if state.get("preferred") == "reserve" else ""
    lines = [PREFIX + json.dumps(state, separators=(",", ":"))]
    if selected == DEFAULT:
        lines.append(f"pool {DEFAULT} iburst{prefer}")
    else:
        lines.extend((f"server {selected} iburst{prefer}", f"pool {DEFAULT} iburst noselect"))
    return "\n".join(lines) + "\n"


def render_gps_config(content, preferred):
    lines = content.splitlines(keepends=True)
    matches = [index for index, line in enumerate(lines)
               if line.startswith("refclock ") and " refid GPS " in line]
    if len(matches) != 1:
        raise ValueError("GPS-kilden i Chrony kunne ikke identificeres.")
    index = matches[0]
    tokens = [token for token in lines[index].split() if token != "prefer"]
    if preferred == "gps":
        tokens.append("prefer")
    lines[index] = " ".join(tokens) + "\n"
    return "".join(lines)


def replace_config(path, content):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".backup-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def chronyc(*args):
    subprocess.run(["/usr/bin/chronyc", *args], check=True, timeout=3,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def apply_policy(preferred, update_gps):
    if update_gps:
        chronyc("selectopts", "GPS", "+prefer" if preferred == "gps" else "-prefer")
    chronyc("reload", "sources")
    chronyc("reselect")


def change(request):
    if not isinstance(request, dict):
        raise ValueError("Ugyldig anmodning.")
    action = request.get("action")
    name = request.get("server") if action == "prefer" else server_address(request.get("server"))
    if action == "prefer" and name not in ("gps", "reserve"):
        raise ValueError("Vælg GPS eller den eksterne reserve.")
    lock_path = SOURCES.parent / ".dashboard-backup.lock"
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = read_state()
        servers = state["servers"]
        old_preferred = state["preferred"]
        old_selected = state["selected"]
        if action == "add":
            if name in servers:
                raise ValueError("Serveren er allerede på listen.")
            if len(servers) >= 20:
                raise ValueError("Der kan gemmes op til 20 servere.")
            servers.append(name)
        elif action == "remove":
            if name == state["selected"]:
                raise ValueError("Vælg en anden reserve, før du fjerner denne server.")
            if name not in servers:
                raise ValueError("Serveren findes ikke på listen.")
            servers.remove(name)
        elif action == "select":
            if name not in servers:
                raise ValueError("Tilføj serveren på listen først.")
            state["selected"] = name
        elif action == "prefer":
            state["preferred"] = name
        else:
            raise ValueError("Ukendt handling.")
        update_gps = state["preferred"] != old_preferred
        update_chrony = update_gps or state["selected"] != old_selected
        if not update_chrony:
            replace_config(SOURCES, render_sources(state))
            return state
        old_sources = SOURCES.read_text(encoding="ascii")
        old_gps = GPS_CONFIG.read_text(encoding="ascii") if update_gps else None
        next_gps = render_gps_config(old_gps, state["preferred"]) if update_gps else None
        try:
            replace_config(SOURCES, render_sources(state))
            if update_gps:
                replace_config(GPS_CONFIG, next_gps)
            apply_policy(state["preferred"], update_gps)
        except (OSError, subprocess.SubprocessError):
            replace_config(SOURCES, old_sources)
            if update_gps:
                replace_config(GPS_CONFIG, old_gps)
            try:
                apply_policy(old_preferred, update_gps)
            except (OSError, subprocess.SubprocessError):
                print("Chrony policy reload failed after restoring configuration", file=sys.stderr)
            return {"error": "Chrony kunne ikke indlæse den valgte tidskilde."}
        return state


def main():
    try:
        data = sys.stdin.buffer.readline(1025)
        if len(data) > 1024:
            raise ValueError("Anmodningen er for stor.")
        result = change(json.loads(data))
    except ValueError as error:
        result = {"error": str(error)}
    except OSError:
        result = {"error": "Serveren kunne ikke gemme ændringen."}
    print(json.dumps(result, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
