#!/usr/bin/env python3
"""
Battery logger daemon for a local PC or Mac.

Schedule (Mac local time):
  05:00-19:00  -> read both batteries every 20 minutes (:00/:20/:40)
  19:00-05:00  -> read both batteries every 60 minutes (:00)

Each read records: time, channel, serial, SOC %, voltage, current A,
power W, state (CHARGING / DISCHARGING / IDLE), remaining Ah, RSSI.
Appends to output/battery_log.jsonl and rewrites output/battery_latest.json.
Errors are logged as lines too - the daemon never dies on a failed read.

Run by launchd (see install_schedule.sh). Test once with: --once
"""
import asyncio, json, sys, time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from battery_ble import probe_device, match_known, OUT
from bleak import BleakScanner

LOG = OUT / "battery_log.jsonl"
LATEST = OUT / "battery_latest.json"

def interval_minutes(dt):
    return 20 if 5 <= dt.hour < 19 else 60

def seconds_to_next(dt):
    """Seconds until the next aligned slot for the current day/night rule."""
    step = interval_minutes(dt)
    base = dt.replace(second=0, microsecond=0)
    used = base.minute % step
    nxt = base + timedelta(minutes=(step - used) if used else step)
    if dt >= nxt:
        nxt += timedelta(minutes=step)
    return max(30, (nxt - dt).total_seconds())

async def one_cycle():
    stamp = datetime.now().astimezone()
    rows = []
    try:
        found = await BleakScanner.discover(timeout=10, return_adv=True)
    except Exception as e:
        rows.append({"time": stamp.isoformat(timespec="seconds"),
                     "error": f"scan failed: {e}"})
        found = {}
    targets = []
    for dev, adv in (found or {}).values():
        mdata = {str(k): bytes(v).hex(" ")
                 for k, v in (adv.manufacturer_data or {}).items()}
        known = match_known(dev.name or adv.local_name, dev.address, mdata,
                            [str(u) for u in (adv.service_uuids or [])])
        if known:
            targets.append((known["channel"], known["serial"],
                            dev.address, adv.rssi))
    if not targets and found is not None:
        rows.append({"time": stamp.isoformat(timespec="seconds"),
                     "error": "no battery found in scan"})
    for channel, serial, address, rssi in sorted(targets):
        row = {"time": datetime.now().astimezone().isoformat(timespec="seconds"),
               "channel": channel, "serial": serial, "rssi": rssi}
        try:
            result = await probe_device(address, serial)
            basic = next((d for d in result["decoded"]
                          if d.get("soc_percent") is not None), None)
            cells = next((d for d in result["decoded"]
                          if d.get("cell_voltages_v")), None)
            if basic:
                row.update({k: basic.get(k) for k in
                            ("soc_percent", "voltage_v", "current_a",
                             "power_w", "state", "remaining_ah")})
                if cells:
                    cv = cells["cell_voltages_v"]
                    row["cell_delta_mv"] = round((max(cv) - min(cv)) * 1000)
            else:
                row["error"] = "connected but no basic-info response"
        except Exception as e:
            row["error"] = str(e)
        rows.append(row)
    with LOG.open("a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    good = [r for r in rows if "soc_percent" in r]
    LATEST.write_text(json.dumps(
        {"time": stamp.isoformat(timespec="seconds"),
         "schedule": "20 min 05:00-19:00, 60 min 19:00-05:00",
         "readings": good,
         "errors": [r for r in rows if "error" in r]}, indent=2))
    for r in rows:
        print(r, flush=True)
    return rows

async def main():
    if "--once" in sys.argv:
        await one_cycle()
        return
    print(f"Battery logger started {datetime.now().isoformat(timespec='seconds')}",
          flush=True)
    while True:
        try:
            await one_cycle()
        except Exception as e:
            print(f"cycle error: {e}", flush=True)
        wait = seconds_to_next(datetime.now().astimezone())
        print(f"next read in {wait/60:.1f} min", flush=True)
        await asyncio.sleep(wait)

if __name__ == "__main__":
    asyncio.run(main())
