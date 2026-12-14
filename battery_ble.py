#!/usr/bin/env python3
"""
Eco-Worthy battery BLE reader for a local PC or Mac.

READ-ONLY discovery + telemetry tool. Eco-Worthy uses different
BLE dialects on different battery families, so this app:
  1. scan   - lists every BLE device nearby (name, address, RSSI, services)
  2. probe  - connects to likely candidates, maps all GATT services, listens
              for notifications, and tries the two known Eco-Worthy query
              dialects (JBD 'DD A5' on FFF0, and BMC1 'AA' on 0001) ONLY on
              the characteristics those dialects belong to
  3. monitor- repeats the working query and writes decoded readings

All results go to output/ as JSON, so you (or Meta Muse on the
same computer) can read them and sync them to any dashboard.
No settings are ever written to the battery. The only bytes sent are the
known read-query frames above, to their matching characteristics.

Requires: pip install bleak   (see install.sh)
macOS: grant Bluetooth permission to Terminal (or your Python) in
System Settings > Privacy & Security > Bluetooth.
Windows/Linux: bleak uses the OS Bluetooth stack; run from a
terminal on a PC within Bluetooth range of the batteries.
Close the Eco-Worthy phone app first - most BMS units allow ONE BLE client.
"""
import argparse, asyncio, json, sys, time
from datetime import datetime, timezone
from pathlib import Path

try:
    from bleak import BleakScanner, BleakClient
except ImportError:
    print("ERROR: bleak is not installed. Run ./install.sh first.")
    sys.exit(1)

OUT = Path(__file__).parent / "output"
OUT.mkdir(exist_ok=True)

KNOWN = []
_kf = Path(__file__).parent / "known_batteries.json"
if _kf.exists():
    try:
        KNOWN = json.loads(_kf.read_text()).get("batteries", [])
    except Exception:
        KNOWN = []

def match_known(name, address, manufacturer_data, service_uuids):
    """Match a scanned device against your known batteries
    (known_batteries.json, which you create from the example file).
    Keys: device ID, its first 6 bytes, and the serial suffix -
    searched in name, address and advertisement data."""
    blob = " ".join([name or "", address or "",
                     json.dumps(manufacturer_data or {}),
                     " ".join(service_uuids or [])]).lower().replace(":", "").replace(" ", "")
    for b in KNOWN:
        for key in (b.get("id_hex", ""), b.get("serial_suffix", "").lower(),
                    b.get("first_6_bytes", "").replace(":", "").lower()):
            if key and key in blob:
                return {"channel": b["channel"], "serial": b["serial"]}
    return None
CANDIDATE_WORDS = ("eco", "ew-", "ew_", "lfp", "bms", "battery", "cubix",
                   "jbd", "xiaoxiang", "smart", "lithium", "48v", "51")

def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

def short(uuid):
    u = str(uuid).lower()
    if u.startswith("0000") and u.endswith("-0000-1000-8000-00805f9b34fb"):
        return u[4:8]
    return u

def is_candidate(name, service_uuids):
    n = (name or "").lower()
    if any(w in n for w in CANDIDATE_WORDS):
        return True
    s = {short(u) for u in (service_uuids or [])}
    return bool(s & {"fff0", "0001", "ffe0", "ff00"})

# ---------------- decoders (only used when a frame matches) ----------------

def decode_jbd_basic(p):
    """JBD basic-info payload (after DD 03 len), big-endian."""
    if len(p) < 23:
        return None
    u16 = lambda i: int.from_bytes(p[i:i+2], "big")
    i16 = lambda i: int.from_bytes(p[i:i+2], "big", signed=True)
    temps, n = [], p[22] if len(p) > 22 else 0
    for k in range(n):
        off = 23 + k * 2
        if off + 2 <= len(p):
            temps.append(round(u16(off) * 0.1 - 273.1, 1))
    d = u16(10)
    cur = i16(2) * 0.01  # JBD sign: charge is positive, discharge negative
    return {"protocol": "JBD", "voltage_v": round(u16(0) * 0.01, 2),
            "current_a": round(cur, 2),
            "state": ("CHARGING" if cur > 0.05 else
                      "DISCHARGING" if cur < -0.05 else "IDLE"),
            "power_w": round(u16(0) * 0.01 * i16(2) * 0.01, 1),
            "remaining_ah": round(u16(4) * 0.01, 2),
            "nominal_ah": round(u16(6) * 0.01, 2),
            "soc_percent": p[19] if len(p) > 19 else None,
            "cycles": u16(8),
            "production_date": f"{2000 + (d >> 9)}-{(d >> 5) & 0xF:02d}-{d & 0x1F:02d}",
            "balance_status": u16(12), "protection_status": u16(16),
            "firmware": f"{p[18] >> 4}.{p[18] & 0xF}" if len(p) > 18 else None,
            "cell_count": p[21] if len(p) > 21 else None,
            "temperatures_c": temps}

def decode_jbd_cells(p):
    cells = [int.from_bytes(p[i:i+2], "big") / 1000.0
             for i in range(0, len(p) - 1, 2)]
    return {"protocol": "JBD", "cell_voltages_v": cells} if cells else None

def jbd_frame(cmd, payload=b""):
    body = bytes([0xDD, 0xA5, cmd, len(payload)]) + payload
    chk = (0x10000 - sum(body[2:])) & 0xFFFF
    return body + chk.to_bytes(2, "big") + b"\x77"

def parse_jbd_frames(buf):
    out = []
    while len(buf) >= 7 and buf[0] == 0xDD:
        ln, end = buf[3], 4 + buf[3] + 3
        if len(buf) < end or buf[end - 1] != 0x77:
            break
        # Response frame: DD <cmd> <status> <len> <payload> <chk> 77
        # (buf[2] is status, NOT the command - that was the v1 bug that
        # made real responses decode to 0 readings on 2026-12-05.)
        payload, cmd = buf[4:4 + buf[3]], buf[1]
        if cmd == 0x03:
            d = decode_jbd_basic(payload)
        elif cmd == 0x04:
            d = decode_jbd_cells(payload)
        elif cmd == 0x05:
            d = {"protocol": "JBD", "device_name": payload.decode("utf-8", "replace")}
        else:
            d = None
        out.append({"cmd": cmd, "raw_hex": buf[:end].hex(" "), "decoded": d})
        buf = buf[end:]
    return out, buf

def bmc1_frame(cmd):
    chk = (cmd + 0) & 0xFFFF  # len=0, sum = cmd..last payload byte
    return bytes([0xAA, cmd, 0x00, chk & 0xFF, (chk >> 8) & 0xFF])

def parse_bmc1_frames(buf):
    out = []
    while len(buf) >= 5 and buf[0] == 0xAA:
        ln, end = buf[2], 3 + buf[2] + 2
        if len(buf) < end:
            break
        payload, cmd, d = buf[3:3 + buf[2]], buf[1], None
        if cmd == 0x21 and len(payload) >= 18:
            u32 = lambda i: int.from_bytes(payload[i:i+4], "little")
            i32 = lambda i: int.from_bytes(payload[i:i+4], "little", signed=True)
            v, a = u32(0) * 0.001, i32(4) * 0.001
            d = {"protocol": "BMC1", "voltage_v": round(v, 2),
                 "current_a": round(a, 2), "power_w": round(v * a, 1),
                 "soc_percent": payload[8], "soh_percent": payload[9],
                 "remaining_ah": round(u32(10) * 0.001, 2),
                 "nominal_ah": round(u32(14) * 0.001, 2),
                 "temperatures_c": list(payload[20:])}
        elif cmd == 0x22 and payload:
            d = {"protocol": "BMC1", "cell_voltages_v":
                 [int.from_bytes(payload[i:i+2], "little") / 1000.0
                  for i in range(0, len(payload) - 1, 2)]}
        out.append({"cmd": cmd, "raw_hex": buf[:end].hex(" "), "decoded": d})
        buf = buf[end:]
    return out, buf

# ---------------- commands ----------------

async def cmd_scan(seconds):
    print(f"Scanning {seconds}s... (batteries ON, phone app CLOSED)")
    found = await BleakScanner.discover(timeout=seconds, return_adv=True)
    rows = []
    for dev, adv in found.values():
        mdata = {str(k): bytes(v).hex(" ")
                 for k, v in (adv.manufacturer_data or {}).items()}
        known = match_known(dev.name or adv.local_name, dev.address, mdata,
                            [str(u) for u in (adv.service_uuids or [])])
        rows.append({"name": dev.name or adv.local_name or "",
                     "address": dev.address, "rssi": adv.rssi,
                     "service_uuids": [str(u) for u in (adv.service_uuids or [])],
                     "manufacturer_data": mdata,
                     "known_battery": known,
                     "candidate": bool(known) or is_candidate(
                         dev.name or adv.local_name, adv.service_uuids)})
    rows.sort(key=lambda r: (not r["candidate"], -(r["rssi"] or -999)))
    result = {"time": now(), "mode": "scan", "devices": rows}
    (OUT / "battery_scan.json").write_text(json.dumps(result, indent=2))
    for r in rows:
        tag = ""
        if r.get("known_battery"):
            tag = (f"  <<< BATTERY channel {r['known_battery']['channel']} "
                   f"{r['known_battery']['serial']}")
        print(f"{'*' if r['candidate'] else ' '} {r['name'] or '(no name)':30} "
              f"{r['address']}  RSSI {r['rssi']}  {r['service_uuids']}{tag}")
    print(f"\nSaved: output/battery_scan.json  ({len(rows)} devices, "
          f"{sum(r['candidate'] for r in rows)} candidates marked *)")
    return rows

async def probe_device(address, label=""):
    print(f"\n=== Probing {label} {address} ===")
    frames, gatt = [], []
    buf = {"jbd": b"", "bmc1": b""}
    decoded = []

    def on_notify(_sender, data):
        raw = bytes(data)
        frames.append({"time": now(), "hex": raw.hex(" ")})
        print("  NOTIFY:", raw.hex(" "))
        for key, parser in (("jbd", parse_jbd_frames), ("bmc1", parse_bmc1_frames)):
            buf[key] += raw
            parsed, buf[key] = parser(buf[key])
            for p in parsed:
                if p.get("decoded"):
                    decoded.append(p["decoded"])
                    print("  DECODED:", json.dumps(p["decoded"]))

    async with BleakClient(address, timeout=30) as client:
        for svc in client.services:
            entry = {"service": str(svc.uuid), "characteristics": []}
            for ch in svc.characteristics:
                entry["characteristics"].append(
                    {"uuid": str(ch.uuid), "properties": list(ch.properties)})
                if "read" in ch.properties:
                    try:
                        val = await client.read_gatt_char(ch.uuid)
                        entry["characteristics"][-1]["read_hex"] = bytes(val).hex(" ")
                        entry["characteristics"][-1]["read_ascii"] = \
                            bytes(val).decode("utf-8", "replace")
                    except Exception as e:
                        entry["characteristics"][-1]["read_error"] = str(e)
                if "notify" in ch.properties or "indicate" in ch.properties:
                    try:
                        await client.start_notify(ch.uuid, on_notify)
                    except Exception as e:
                        print(f"  notify failed on {ch.uuid}: {e}")
            gatt.append(entry)
        print("GATT map saved. Listening 5s for spontaneous data...")
        await asyncio.sleep(5)

        # JBD dialect: these rack batteries advertise service FF00
        # (verified in his scan, 2026-12-05) - that is the JBD BLE module
        # service: write FF02, notify FF01, frames DD A5 .. 77.
        # Older modules use FFF0/FFF2/FFF1 instead; support both.
        chars = {short(c.uuid): c.uuid for s in client.services
                 for c in s.characteristics}
        jbd_write = chars.get("ff02") or chars.get("fff2")
        if jbd_write:
            print(f"Trying JBD queries (write {short(jbd_write)})...")
            for cmd in (0x03, 0x04, 0x05):
                await client.write_gatt_char(jbd_write, jbd_frame(cmd),
                                             response=False)
                await asyncio.sleep(2)
        # BMC1 dialect: service 0001, write 0002, notify 0003
        if "0002" in chars and short(chars.get("0002", "")) == "0002":
            print("Trying BMC1 queries (0001)...")
            for cmd in (0x20, 0x21, 0x22):
                await client.write_gatt_char(chars["0002"], bmc1_frame(cmd),
                                             response=False)
                await asyncio.sleep(2)
        await asyncio.sleep(3)
    result = {"address": address, "name": label, "gatt": gatt,
              "raw_frames": frames, "decoded": decoded}
    print(f"Decoded readings: {len(decoded)} | Raw frames: {len(frames)}")
    return result

async def cmd_probe(address, seconds):
    targets = []
    if address:
        targets = [(address, "")]
    else:
        for r in await cmd_scan(seconds):
            if r["candidate"]:
                targets.append((r["address"], r["name"]))
    if not targets:
        print("\nNo candidate found automatically. Run with an address:")
        print("  .venv/bin/python battery_ble.py probe --address <ADDRESS FROM SCAN>")
        return
    results = []
    for addr, name in targets:
        try:
            results.append(await probe_device(addr, name))
        except Exception as e:
            print(f"  FAILED: {e}")
            results.append({"address": addr, "name": name, "error": str(e)})
    out = {"time": now(), "mode": "probe", "results": results}
    (OUT / "battery_data.json").write_text(json.dumps(out, indent=2))
    print("\nSaved: output/battery_data.json")
    print("Send that file (or its contents) back to Lola to decode the protocol.")

async def cmd_monitor(address, seconds):
    """Re-probe every 15s and append decoded readings to a log."""
    end = time.time() + seconds
    log = OUT / "battery_log.jsonl"
    print(f"Monitoring {address} for {seconds}s, logging to {log}")
    while time.time() < end:
        r = await probe_device(address)
        with log.open("a") as f:
            f.write(json.dumps({"time": now(), "decoded": r["decoded"],
                                "raw_count": len(r["raw_frames"])}) + "\n")
        await asyncio.sleep(10)
    print("Done. Log:", log)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["scan", "probe", "monitor"])
    ap.add_argument("--address", default=None,
                    help="BLE address/UUID from the scan (required for monitor)")
    ap.add_argument("--seconds", type=int, default=None)
    a = ap.parse_args()
    if a.mode == "scan":
        asyncio.run(cmd_scan(a.seconds or 15))
    elif a.mode == "probe":
        asyncio.run(cmd_probe(a.address, a.seconds or 15))
    else:
        if not a.address:
            ap.error("monitor needs --address (copy it from the scan output)")
        asyncio.run(cmd_monitor(a.address, a.seconds or 120))

if __name__ == "__main__":
    main()
