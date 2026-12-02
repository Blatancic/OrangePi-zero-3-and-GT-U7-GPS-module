from datetime import datetime, timezone
import argparse
import grp
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
import backup
import admin_password

CHRONY = Path("/etc/chrony/chrony.conf")
GPSD = Path("/etc/default/gpsd")
DIETPI = Path("/boot/dietpi.txt")
ENV = Path("/etc/default/gps-dashboard")
UNIT_DIR = Path("/etc/systemd/system")
BACKUPS = Path("/var/backups/gps-ntp")
GROUP = "gps-ntp-admin"
UNITS = (
    "gps-dashboard.service", "gps-ntp-backup.socket", "gps-ntp-backup@.service",
    "gps-ntp-measurement.service", "gps-ntp-measurement.timer",
    "gps-ptp-status.service", "gps-ptp-status.timer", "gps-ptp-clients.service",
    "gps-ntp-clients.service", "gps-ntp-clients.timer",
)
ENABLE = (
    "chrony.service", "gpsd.socket", "gpsd.service",
    "gps-ntp-backup.socket", "gps-dashboard.service", "gps-ntp-measurement.timer",
    "gps-ntp-clients.timer",
)
RESTART = ("chrony.service", "gpsd.service", "gps-dashboard.service")


def run(*args, capture=False, check=True):
    return subprocess.run(args, text=True, capture_output=capture, check=check, timeout=60)


def device_path(value):
    if not re.fullmatch(r"/dev/tty(?:ACM|USB)[0-9]+", value):
        raise argparse.ArgumentTypeError("Brug den virkelige enhed, f.eks. /dev/ttyACM0.")
    return value


def replace_setting(text, name, value):
    pattern = rf"(?m)^[ \t]*{re.escape(name)}=.*$"
    output, count = re.subn(pattern, f"{name}={value}", text)
    if count > 1:
        raise ValueError(f"Indstillingen {name} forekommer flere gange.")
    return output if count else text.rstrip("\n") + f"\n{name}={value}\n"


def render_chrony_main(text):
    result = []
    for line in text.splitlines():
        fields = line.split()
        if fields == ["pool", backup.DEFAULT, "iburst"]:
            result.append("# Debian-puljen styres via sources.d/dashboard-backup.sources")
        elif re.match(r"^\s*(server|pool|peer)\s+", line):
            raise ValueError("chrony.conf indeholder en separat NTP-kilde. Gennemgå den før installation.")
        else:
            result.append(line)
    for directive in ("confdir /etc/chrony/conf.d", "sourcedir /etc/chrony/sources.d"):
        if directive not in result:
            result.append(directive)
    return "\n".join(result) + "\n"


def existing_gps_offset(socket_path):
    try:
        config = backup.GPS_CONFIG.read_text()
    except FileNotFoundError:
        return ""
    for line in config.splitlines():
        fields = line.partition("#")[0].split()
        if fields[:3] == ["refclock", "SOCK", socket_path] and "offset" in fields[3:]:
            index = fields.index("offset", 3)
            if index + 1 == len(fields):
                raise ValueError("GPS-refclocket har en offset uden værdi.")
            return f" offset {fields[index + 1]}"
    return ""


def make_plan(args):
    if backup.SOURCES.exists():
        state = backup.read_state()
        if state["preferred"] not in ("gps", "reserve") or state["selected"] not in state["servers"]:
            raise ValueError("Reservelisten indeholder en ukendt konfiguration.")
        if any(backup.server_address(host) != host for host in state["servers"]):
            raise ValueError("Reservelisten indeholder et ugyldigt servernavn.")
    else:
        state = {"servers": [backup.DEFAULT], "selected": backup.DEFAULT, "preferred": "gps"}
    prefer = " prefer" if state["preferred"] == "gps" else ""
    gps_socket = f"/run/chrony.clk.{Path(args.gps_device).name}.sock"
    offset = existing_gps_offset(gps_socket)
    gps = (f"refclock SOCK {gps_socket} "
           f"refid GPS poll 3 precision 1e-1 delay 0.6{offset}{prefer}\n")
    gps += "".join(f"allow {network}\n" for network in args.ntp_allow) if args.ntp_allow else "allow\n"
    gpsd = replace_setting(GPSD.read_text(), "DEVICES", f'"{args.gps_device}"')
    gpsd = replace_setting(gpsd, "GPSD_OPTIONS", '"-n"')
    config = {
        CHRONY: render_chrony_main(CHRONY.read_text()),
        GPSD: gpsd,
        DIETPI: replace_setting(DIETPI.read_text(), "CONFIG_NTP_MODE", "0"),
        backup.GPS_CONFIG: gps,
        backup.SOURCES: backup.render_sources(state),
        ENV: (f"GPS_DEVICE={args.gps_device}\n"
              f"EDITOR_ORIGIN=http://{args.server_ip}\nDASHBOARD_SERVER_IP={args.server_ip}\n"),
        UNIT_DIR / "gpsd.service.d/chrony.conf": (ROOT / "systemd/gpsd-chrony.conf").read_text(),
    }
    config[UNIT_DIR / "gps-ptp.service.d/dashboard.conf"] = (
        ROOT / "systemd/gps-ptp-dashboard.conf").read_text()
    for name in UNITS:
        config[UNIT_DIR / name] = (ROOT / "systemd" / name).read_text()
    for name in ("dashboard.py", "backup.py", "index.html", "admin_password.py", "ptp-status.py", "dashboard_history.py", "ntp-clients.py",
                 "ptp-clients.py", "ptp_settings.py"):
        config[Path("/opt/gps-dashboard") / name] = (ROOT / "src" / name).read_text()
    config[Path("/opt/gps-ntp-measurement/measure.py")] = (ROOT / "src/measure.py").read_text()
    return config


def check_host(args):
    if os.geteuid() != 0:
        raise ValueError("Kør med sudo eller fra en root-terminal.")
    for name in ("chronyd", "chronyc", "gpsd", "systemctl", "systemd-analyze", "ss", "ip", "dpkg", "dpkg-query"):
        if not shutil.which(name):
            raise ValueError(f"Kommandoen {name} mangler. Installér pakkerne i trin 4.")
    for name, required in (("chrony", "4.6"), ("gpsd", "3.25")):
        actual = run("dpkg-query", "-W", "-f=${Version}", name, capture=True).stdout
        run("dpkg", "--compare-versions", actual, "ge", required)
    if not stat.S_ISCHR(Path(args.gps_device).stat().st_mode):
        raise ValueError(f"{args.gps_device} er ikke en seriel tegnenhed.")
    interfaces = json.loads(run("ip", "-j", "-4", "addr", "show", capture=True).stdout)
    local_ips = {entry["local"] for interface in interfaces for entry in interface.get("addr_info", [])}
    if str(args.server_ip) not in local_ips:
        raise ValueError(f"Serveradressen {args.server_ip} er ikke tildelt denne enhed.")
    listeners = run("ss", "-H", "-ltnp", "sport = :80", capture=True).stdout.splitlines()
    if listeners:
        pid = run("systemctl", "show", "-p", "MainPID", "--value", "gps-dashboard.service",
                  capture=True, check=False).stdout.strip()
        if not pid.isdigit() or pid == "0" or any(f"pid={pid}," not in line for line in listeners):
            raise ValueError("TCP-port 80 bruges allerede af en anden tjeneste.")


def write_file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = path.stat() if path.exists() else None
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            if previous:
                os.fchown(stream.fileno(), previous.st_uid, previous.st_gid)
            mode = stat.S_IMODE(previous.st_mode) if previous else 0o644
            os.fchmod(stream.fileno(), 0o600 if path == admin_password.CONFIG else mode)
            os.fsync(stream.fileno())
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def is_enabled(unit):
    result = run("systemctl", "is-enabled", unit, capture=True, check=False)
    return result.stdout.strip() == "enabled"


def verify_http():
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(12):
        try:
            with client.open("http://127.0.0.1/api/backups", timeout=2) as response:
                result = json.load(response)
                if (result.get("preferred") in ("gps", "reserve")
                        and result.get("password_required") is True and result.get("editable") is False):
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise RuntimeError("Dashboardet svarer ikke med sin NTP-konfiguration.")


def install(plan):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    saved = BACKUPS / stamp
    saved.mkdir(parents=True, mode=0o700)
    originals = {}
    for path in plan:
        if path.exists():
            destination = saved / path.relative_to("/")
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            originals[path] = destination
    was_enabled = {unit: is_enabled(unit) for unit in ENABLE}
    ptp_units = ("gps-ptp-status.timer", "gps-ptp-clients.service")
    was_active = {unit: run("systemctl", "is-active", "--quiet", unit, check=False).returncode == 0
                  for unit in (*ENABLE, *ptp_units)}
    try:
        grp.getgrnam(GROUP)
    except KeyError:
        run("groupadd", "--system", GROUP)
    try:
        for path, content in plan.items():
            write_file(path, content)
        run("chronyd", "-p", "-f", str(CHRONY), capture=True)
        run("systemd-analyze", "verify", *(str(UNIT_DIR / name) for name in UNITS))
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", *ENABLE)
        run("systemctl", "start", "gps-ntp-backup.socket")
        run("systemctl", "restart", *RESTART)
        verify_http()
        run("systemctl", "start", "gps-ntp-measurement.timer", "gps-ntp-clients.timer")
        if run("systemctl", "is-active", "--quiet", "gps-ptp.service", check=False).returncode == 0:
            run("systemctl", "start", *ptp_units)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        for unit in ptp_units:
            if not was_active[unit]:
                run("systemctl", "stop", unit, capture=True, check=False)
        for unit in reversed(ENABLE):
            if not was_enabled[unit]:
                run("systemctl", "disable", unit, capture=True, check=False)
            if not was_active[unit]:
                run("systemctl", "stop", unit, capture=True, check=False)
        for path in plan:
            if path in originals:
                shutil.copy2(originals[path], path)
            else:
                path.unlink(missing_ok=True)
        run("systemctl", "daemon-reload")
        for unit in RESTART:
            if was_active[unit]:
                run("systemctl", "restart", unit, check=False)
        raise
    return saved


def main():
    parser = argparse.ArgumentParser(description="Installér GPS-NTP og dashboard på DietPi.")
    parser.add_argument("--server-ip", type=ipaddress.IPv4Address, required=True)
    parser.add_argument("--editor-ip", help=argparse.SUPPRESS)
    parser.add_argument("--gps-device", type=device_path, default="/dev/ttyACM0")
    parser.add_argument("--ntp-allow", action="append", type=ipaddress.ip_network, default=[],
                        metavar="NET", help="Tillad et bestemt subnet. Kan gentages. Standard: alle adresser.")
    args = parser.parse_args()
    try:
        check_host(args)
        password = None
        with admin_password.admin_lock():
            plan = make_plan(args)
            if admin_password.CONFIG.exists():
                config = admin_password.CONFIG.read_text(encoding="ascii")
                if not admin_password.valid_config(config):
                    raise ValueError("The existing dashboard password configuration is invalid.")
            else:
                password = secrets.token_urlsafe(18)
                config = admin_password.password_config(password)
            plan[admin_password.CONFIG] = config
            saved = install(plan)
    except subprocess.CalledProcessError as error:
        sys.exit(error.stderr.strip() if error.stderr else str(error))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
    print(f"Dashboard: http://{args.server_ip}/")
    print(f"Konfiguration før installation: {saved}")
    if password is not None:
        print(f"Dashboard administrator password (save it now): {password}")
    print("Change it later with: sudo python3 /opt/gps-dashboard/admin_password.py")


if __name__ == "__main__":
    main()
