# ecow-batt-reader 🔋

**Read your Eco-Worthy battery by Bluetooth from your own PC or Mac —
built to work very good with [Meta Muse](https://muse.ai).**

No cloud account. No vendor app holding your data. This small reader
talks Bluetooth (BLE) directly to your battery from a local computer,
logs charge %, voltage, current, watts, remaining Ah and cell spread
to plain JSON files, and lets you sync that data to **any dashboard**
you like — a Muse Space, a web page, a spreadsheet, Home Assistant,
whatever reads JSON.

And because the read happens locally, over Bluetooth, **you never
share your network information with any device or appliance**: the
battery does not join your Wi-Fi, nothing is exposed to your LAN or
the internet, and no third-party server sees your system. The only
thing that ever leaves the computer is the summary *you* choose to
sync.

## Why local? Why Meta Muse?

Deploy it on a **local PC or Mac with the Muse app** on the same
machine, within Bluetooth range of the batteries. The logger reads
on a schedule; Muse verifies the readings, keeps your dashboard
current, and answers in plain English — *"how full are the batteries,
are they charging, how did last night go?"* — from your own local
files. Your data stays yours.

## What it does

- `scan` — list nearby BLE devices, tag your known batteries
- `probe` — connect read-only, map GATT services, decode telemetry
  (JBD `DD A5` dialect on service FF00/FFF0, BMC1 `AA` dialect)
- `battery_logger.py` — everyday logger: every 20 min by day,
  hourly at night, appending `output/battery_log.jsonl` and rewriting
  `output/battery_latest.json` for dashboards to sync from

**Read-only by design:** no settings are ever written to the battery.
The only bytes sent are the known read-query frames.

Tested with Eco-Worthy 51.2V 100Ah LiFePO4 rack batteries
(ECO-LFP4810002 family). Other Eco-Worthy families may use a
different BLE dialect — `scan`/`probe` are discovery-first for
exactly that reason.

## Deploy on a local PC or Mac

This GitHub repo is the code, not a running service. It must run on
a computer near the batteries:

```bash
bash install.sh                      # macOS: venv + bleak
cp known_batteries.example.json known_batteries.json
# edit known_batteries.json with YOUR battery serial suffix / ID
.venv/bin/python battery_ble.py scan
.venv/bin/python battery_ble.py probe
bash install_schedule.sh             # macOS: logger at login, always on
```

Windows/Linux: create a venv, `pip install -r requirements.txt`, run
the same Python commands, and schedule `battery_logger.py` with Task
Scheduler / cron / systemd.

Before you start:

- Close the Eco-Worthy phone app — most BMS units allow **one** BLE
  client at a time.
- macOS: allow Bluetooth for Terminal/Python in
  System Settings → Privacy & Security → Bluetooth.
- Stay in Bluetooth range (~10 m, less through walls).
- Keep the computer on and awake for scheduled reads.

`known_batteries.json` and everything in `output/` are **yours** —
they are git-ignored and never need to be shared.

## License

MIT — see [LICENSE](LICENSE). Not affiliated with Eco-Worthy.
