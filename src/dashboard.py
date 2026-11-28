import argparse
import csv
import json
import math
import os
import socket
import subprocess
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

from admin_password import LEGACY_KEY, VERIFIER_KEY, verify_password
from backup import SOCKET, read_state


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def host_local_time(instant):
    try:
        with Path("/etc/localtime").open("rb") as zone_file:
            zone = ZoneInfo.from_file(zone_file)
    except (OSError, ValueError):
        return instant.astimezone()
    return instant.astimezone(zone)


def integer(value):
    return value if type(value) is int and value >= 0 else None


def number(value, minimum, maximum):
    if type(value) in (int, float) and math.isfinite(value) and minimum <= value <= maximum:
        return value
    return None


def satellite_view(report):
    satellites = []
    for sat in report.get("satellites", []):
        if not isinstance(sat, dict):
            continue
        prn = integer(sat.get("PRN"))
        if prn is None or prn == 0:
            continue
        satellites.append({
            "prn": prn,
            "gnssid": integer(sat.get("gnssid")),
            "svid": integer(sat.get("svid")),
            "az": number(sat.get("az"), 0, 360),
            "el": number(sat.get("el"), -90, 90),
            "signal": number(sat.get("ss"), 0, 100),
            "used": sat.get("used") is True,
        })
    visible = integer(report.get("nSat"))
    used = integer(report.get("uSat"))
    return {
        "visible": len(satellites) if visible is None else visible,
        "used": sum(sat["used"] for sat in satellites) if used is None else used,
        "satellites": satellites,
    }


class Monitor:
    def __init__(self, gps_device):
        self.gps_device = gps_device
        self.lock = threading.Lock()
        self.connected = False
        self.tpv = None
        self.sky = None
        self.ntp = None

    def watch_gps(self):
        while True:
            try:
                with socket.create_connection(("127.0.0.1", 2947), timeout=12) as conn:
                    watch = {"enable": True, "json": True, "device": self.gps_device}
                    conn.sendall(("?WATCH=" + json.dumps(watch) + ";\n").encode("ascii"))
                    with self.lock:
                        self.connected = True
                    with conn.makefile("rb") as stream:
                        for line in stream:
                            try:
                                report = json.loads(line)
                            except ValueError:
                                continue
                            self.update_gps(report)
            except OSError:
                pass
            finally:
                with self.lock:
                    self.connected = False
                    self.tpv = self.sky = None
            time.sleep(2)

    def update_gps(self, report):
        kind = report.get("class")
        timestamp = time.monotonic()
        with self.lock:
            if kind == "TPV":
                utc = report.get("time")
                self.tpv = (timestamp, {
                    "mode": integer(report.get("mode")),
                    "utc": utc if isinstance(utc, str) else None,
                    "received": utc_now(),
                })
            elif kind == "SKY" and ("satellites" in report or "nSat" in report):
                self.sky = (timestamp, satellite_view(report))
            elif kind == "DEVICE" and report.get("activated") == 0:
                self.tpv = self.sky = None

    def watch_chrony(self):
        while True:
            result = {"available": False}
            try:
                output = subprocess.check_output(
                    ["/usr/bin/chronyc", "-n", "-c", "-h", "127.0.0.1", "tracking"],
                    timeout=3, text=True, stderr=subprocess.DEVNULL,
                )
                fields = next(csv.reader(output.splitlines()))
                result = {
                    "available": True,
                    "reference": fields[0].upper(),
                    "source": fields[1],
                    "stratum": int(fields[2]),
                    "synchronized": 1 <= int(fields[2]) <= 15 and fields[13] in
                    ("Normal", "Insert second", "Delete second"),
                }
                result["gps_active"] = result["synchronized"] and result["reference"] == "47505300"
            except (OSError, subprocess.SubprocessError, ValueError, IndexError, StopIteration):
                pass
            with self.lock:
                self.ntp = result
            time.sleep(3)

    def snapshot(self):
        now = time.monotonic()
        instant = datetime.now(timezone.utc)
        local = host_local_time(instant)
        with self.lock:
            tpv = self.tpv[1] if self.tpv and now - self.tpv[0] < 12 else None
            sky = self.sky[1] if self.sky and now - self.sky[0] < 20 else None
            return {
                "gps": {"connected": self.connected, "fix": tpv, "sky": sky},
                "ntp": self.ntp or {"available": False},
                "updated": instant.isoformat(timespec="seconds"),
                "server_time_ms": int(instant.timestamp() * 1000),
                "server_utc_offset_seconds": int(local.utcoffset().total_seconds()),
                "server_timezone": local.tzname(),
            }


class Dashboard(BaseHTTPRequestHandler):
    def can_edit_backups(self):
        scheme, _, token = self.headers.get("Authorization", "").partition(" ")
        if scheme != "Bearer" or not self.server.admin_verifier:
            return False
        with self.server.auth_slots:
            return verify_password(token, self.server.admin_verifier)

    def send_json(self, data, status=200):
        self.send_body(json.dumps(data, allow_nan=False).encode(), "application/json", status)

    def do_GET(self):
        if self.path == "/api/status":
            self.send_json(self.server.monitor.snapshot())
        elif self.path == "/api/backups":
            try:
                state = read_state()
            except (OSError, ValueError):
                self.send_json({"error": "Could not read the backup list."}, 503)
                return
            editable = self.can_edit_backups()
            self.send_json({**state, "editable": editable,
                            "password_required": bool(self.server.admin_verifier) and not editable})
        elif self.path == "/":
            self.send_body(self.server.page, "text/html; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/backups":
            self.send_error(404)
            return
        if (not self.can_edit_backups() or self.headers.get("Origin") != self.server.editor_origin
                or "http://" + self.headers.get("Host", "") != self.server.editor_origin
                or self.headers.get("X-Backup-Edit") != "1"):
            self.send_json({"error": "This connection is read-only."}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1024 or self.headers.get_content_type() != "application/json":
                raise ValueError
            self.connection.settimeout(4)
            request = json.loads(self.rfile.read(length))
            encoded = json.dumps(request, separators=(",", ":")).encode()
            if len(encoded) >= 1024:
                raise ValueError
        except (OSError, ValueError, RecursionError):
            self.send_json({"error": "Invalid request."}, 400)
            return
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as helper:
                helper.settimeout(12)
                helper.connect(SOCKET)
                helper.sendall(encoded + b"\n")
                with helper.makefile("rb") as result:
                    message = json.loads(result.readline(8192))
        except (OSError, ValueError):
            self.send_json({"error": "Could not confirm the change. Reload the list."}, 503)
            return
        self.send_json({**message, "editable": True}, 400 if "error" in message else 200)

    def send_body(self, body, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class DualStackServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--gps-device", default="/dev/ttyACM0")
    parser.add_argument("--editor-ip", help=argparse.SUPPRESS)
    parser.add_argument("--editor-origin")
    args = parser.parse_args()
    monitor = Monitor(args.gps_device)
    server = DualStackServer(("::", args.port), Dashboard)
    server.page = Path(__file__).with_name("index.html").read_bytes()
    server.monitor = monitor
    server.admin_verifier = os.environ.get(VERIFIER_KEY) or os.environ.get(LEGACY_KEY, "")
    server.auth_slots = threading.BoundedSemaphore(2)
    server.editor_origin = args.editor_origin
    for worker in (monitor.watch_gps, monitor.watch_chrony):
        threading.Thread(target=worker, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
