"""Track the senders of PTPv2 end-to-end delay requests."""

from collections import OrderedDict
import json
import os
from pathlib import Path
import socket
import tempfile
import time

from ptp_settings import CONFIG, read_settings


RUNTIME = Path("/run/gps-ptp-clients")
PROTOCOLS = {"L2": 0x88F7, "UDPv4": 0x0800}
WINDOW = 24 * 60 * 60
MAX_CLIENTS = 256
WRITE_INTERVAL = 5


def ipv4_ptp_payload(data):
    if len(data) < 28 or data[0] >> 4 != 4 or data[9] != 17:
        return None
    header = (data[0] & 15) * 4
    total = int.from_bytes(data[2:4], "big")
    fragments = int.from_bytes(data[6:8], "big") & 0x3FFF
    if header < 20 or header + 8 > total or total > len(data) or fragments:
        return None
    destination = int.from_bytes(data[header + 2:header + 4], "big")
    udp_length = int.from_bytes(data[header + 4:header + 6], "big")
    if destination != 319 or udp_length < 8 or header + udp_length > total:
        return None
    return data[header + 8:header + udp_length], socket.inet_ntoa(data[12:16])


def delay_sender(payload, domain):
    if len(payload) < 44 or payload[0] & 15 != 1 or payload[1] & 15 != 2 or payload[4] != domain:
        return None
    if not 44 <= int.from_bytes(payload[2:4], "big") <= len(payload):
        return None
    clock = payload[20:28].hex()
    port = int.from_bytes(payload[28:30], "big")
    return f"{clock[:6]}.{clock[6:10]}.{clock[10:]}-{port}"


def capture_identity(data, source, transport, domain):
    if source[2] == socket.PACKET_OUTGOING:
        return None
    if transport == "UDPv4":
        decoded = ipv4_ptp_payload(data)
        if decoded is None:
            return None
        payload, address = decoded
    else:
        payload = data
        address = source[4].hex(":") if len(source[4]) == 6 else None
    sender = delay_sender(payload, domain)
    return (sender, address) if sender else None


def write_report(clients, now):
    while clients and next(iter(clients.values()))["last_seen"] < now - WINDOW:
        clients.popitem(last=False)
    report = {
        "sampled_monotonic": now,
        "clients": [
            {"port_id": port_id, "address": record["address"], "requests": record["requests"],
             "last_seconds": int(now - record["last_seen"])}
            for port_id, record in reversed(clients.items())
        ],
    }
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=RUNTIME, delete=False) as stream:
        staged = Path(stream.name)
        try:
            json.dump(report, stream, allow_nan=False)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            staged.replace(RUNTIME / "status.json")
        finally:
            staged.unlink(missing_ok=True)


def watch(interface, transport, domain):
    clients = OrderedDict()
    protocol = PROTOCOLS[transport]
    with socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(protocol)) as receiver:
        receiver.bind((interface, protocol))
        receiver.settimeout(1)
        now = time.monotonic()
        write_report(clients, now)
        next_write = now + WRITE_INTERVAL
        while True:
            try:
                data, source = receiver.recvfrom(2048)
            except TimeoutError:
                pass
            else:
                identity = capture_identity(data, source, transport, domain)
                if identity is not None:
                    port_id, address = identity
                    previous = clients.pop(port_id, None)
                    if len(clients) == MAX_CLIENTS:
                        clients.popitem(last=False)
                    clients[port_id] = {"address": address,
                        "requests": (previous["requests"] if previous else 0) + 1,
                        "last_seen": time.monotonic()}
            now = time.monotonic()
            if now >= next_write:
                write_report(clients, now)
                next_write = now + WRITE_INTERVAL


def main():
    interface, settings = read_settings(CONFIG.read_text(encoding="utf-8"))
    transport = settings.get("network_transport", "UDPv4")
    domain = int(settings.get("domainNumber", "0"))
    if not interface or transport not in PROTOCOLS or settings.get("delay_mechanism", "E2E") != "E2E":
        raise SystemExit("PTP client tracking requires a configured L2 or UDPv4 E2E port.")
    watch(interface, transport, domain)


if __name__ == "__main__":
    main()
