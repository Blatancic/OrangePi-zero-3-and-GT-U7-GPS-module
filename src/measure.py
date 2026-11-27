import csv
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess


def chrony_rows(report, *args):
    output = subprocess.check_output(
        ["/usr/bin/chronyc", "-n", "-c", "-h", "127.0.0.1", report, *args],
        text=True, timeout=3,
    )
    return list(csv.reader(output.splitlines()))


def collect():
    tracking = chrony_rows("tracking")[0]
    reference, name, stratum = tracking[:3]
    result = {"reference": name, "stratum": int(stratum), "peers": []}
    if reference.upper() != "47505300" or int(stratum) != 1 or tracking[-1] == "Not synchronised":
        result["status"] = "gps_not_selected"
        return result
    sources = chrony_rows("sources")
    statistics = {row[0]: row for row in chrony_rows("sourcestats")}
    for mode, state, address, peer_stratum, poll, reach, last_rx, *_ in sources:
        if mode != "^" or state not in ("*", "+", "-", "?") or address not in statistics:
            continue
        if int(reach, 8).bit_count() < 3 or int(last_rx) > 2 * (2 ** int(poll)):
            continue
        if state == "?":
            if not 1 <= int(peer_stratum) <= 15:
                continue
            if chrony_rows("sourcename", address) != [["2.debian.pool.ntp.org"]]:
                continue
        _, samples, _, span, _, _, offset, deviation, *_ = statistics[address]
        offset_ms, deviation_ms = float(offset) * 1000, float(deviation) * 1000
        if int(samples) < 4 or not all(map(math.isfinite, (offset_ms, deviation_ms))):
            continue
        result["peers"].append({
            "address": address, "samples": int(samples), "span_seconds": int(span),
            "offset_ms": round(offset_ms, 3), "deviation_ms": round(deviation_ms, 3),
        })
    if len(result["peers"]) < 3:
        result["status"] = "too_few_peers"
    else:
        offsets = [peer["offset_ms"] for peer in result["peers"]]
        result.update(
            status="measured", median_external_offset_ms=round(median(offsets), 3),
            peer_spread_ms=round(max(offsets) - min(offsets), 3),
        )
    return result


def main():
    try:
        record = collect()
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as error:
        record = {"status": "unavailable", "error": str(error)}
    record["measured_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = json.dumps(record, allow_nan=False, separators=(",", ":"))
    log = Path(os.environ["STATE_DIRECTORY"]) / "history.jsonl"
    with log.open("a", encoding="utf-8") as history:
        history.write(line + "\n")
    print(line)


if __name__ == "__main__":
    main()
