import argparse
from datetime import datetime, timezone
import socket
import struct
import sys
import time


NTP_EPOCH = 2_208_988_800


def probe(host):
    family, _, _, _, address = socket.getaddrinfo(host, 123, type=socket.SOCK_DGRAM)[0]
    with socket.socket(family, socket.SOCK_DGRAM) as client:
        client.settimeout(4)
        client.connect(address)
        request = bytearray(48)
        request[0] = 0x23  # NTPv4 client
        seconds, nanos = divmod(time.time_ns(), 1_000_000_000)
        struct.pack_into("!II", request, 40, (seconds + NTP_EPOCH) & 0xffffffff, (nanos << 32) // 1_000_000_000)
        client.send(request)
        reply = client.recv(512)
    if len(reply) < 48 or reply[24:32] != request[40:48] or reply[0] & 7 != 4:
        raise ValueError("Ugyldigt NTP-svar.")
    leap, stratum = reply[0] >> 6, reply[1]
    if leap == 3 or not 1 <= stratum <= 15:
        raise ValueError(f"Serveren er ikke synkroniseret. Stratum {stratum}, leap {leap}.")
    raw_refid = reply[12:16]
    try:
        refid = raw_refid.rstrip(b"\0").decode("ascii") if stratum == 1 else raw_refid.hex()
    except UnicodeDecodeError:
        refid = raw_refid.hex()
    seconds, fraction = struct.unpack_from("!II", reply, 40)
    now = time.time() + NTP_EPOCH
    era = round((now - seconds) / 2**32)
    instant = datetime.fromtimestamp(seconds + era * 2**32 - NTP_EPOCH + fraction / 2**32, timezone.utc)
    print(f"NTP fra {host} på UDP 123 | stratum {stratum} | reference {refid} | {instant.isoformat()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Læs et NTP-svar uden at stille computerens ur.")
    parser.add_argument("host", help="NTP-serverens IP-adresse eller værtsnavn")
    args = parser.parse_args()
    try:
        probe(args.host)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
