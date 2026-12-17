"""Kota over USB: push Claude plan usage to a Flipper Zero through its USB serial console.

Windows' Bluetooth stack is unreliable with the Flipper, so this skips BLE entirely.
It drives a Flipper app that registers a CLI command taking "Q1" usage lines:
  claude_meter  (Claude Monitor, the default)
  codex_meter   (Codex Monitor, also works: same protocol)

Usage:  python kota_usb.py [--port COM6] [--command claude_meter] [--interval 120]
Close qFlipper first: it holds the same port.
"""
import argparse
import re
import sys
import time
from pathlib import Path

import serial
from serial.tools import list_ports

sys.path.insert(0, str(Path(__file__).resolve().parent))
from claude_usage import cached_usage, log, seconds_until  # noqa: E402

FLIPPER_VID, FLIPPER_PID = 0x0483, 0x5740
SESSION_MINS, WEEK_MINS = 300, 10080


def build_frame(usage: dict, now: float) -> bytes:
    values = []
    for key, mins in (("five_hour", SESSION_MINS), ("seven_day", WEEK_MINS)):
        w = usage.get(key)
        if not w or w.get("utilization") is None:
            values += [-1, 0, 0]
        else:
            pct = max(0, min(100, round(w["utilization"])))
            values += [pct, min(2592000, seconds_until(w.get("resets_at"), now)), mins]
    return ("Q1 " + " ".join(map(str, values))).encode("ascii")


def command(port: serial.Serial, name: str, payload: bytes) -> bytes:
    port.reset_input_buffer()
    port.write(b"\r\n" + name.encode() + b" " + payload + b"\r\n")
    port.flush()
    end = time.monotonic() + 4
    buf = bytearray()
    while time.monotonic() < end:
        buf.extend(port.read(max(1, port.in_waiting)))
        m = re.search(rb"METER (READY|R|OK|BAD)\r", buf)
        if m:
            return m.group(1)
        if b"command not found" in buf.lower():
            raise RuntimeError("app not open on the Flipper")
    raise RuntimeError("no answer: open the app on the Flipper and close qFlipper")


def find_port(wanted: str | None) -> str | None:
    if wanted:
        return wanted
    ports = [p.device for p in list_ports.comports() if p.vid == FLIPPER_VID and p.pid == FLIPPER_PID]
    return ports[0] if len(ports) == 1 else None


def run(args) -> None:
    usage, fetched, warned = None, 0.0, ""
    while True:
        name = find_port(args.port)
        if not name:
            if warned != "port":
                log("plug in the Flipper over USB (or pass --port when several are connected)")
                warned = "port"
            time.sleep(5)
            continue
        try:
            with serial.Serial(name, 230400, timeout=0.2, write_timeout=3) as port:
                time.sleep(0.6)
                command(port, args.command, b"poll")
                log(f"connected on {name} ({args.command})")
                warned = ""
                while True:
                    state = command(port, args.command, b"poll")
                    age = time.time() - fetched
                    if age >= args.interval or (state == b"R" and age >= 10):
                        fetched = time.time()
                        try:
                            usage = cached_usage()
                        except Exception as e:  # keep showing the last good numbers
                            log(f"usage fetch failed: {e}")
                            if usage is None:
                                command(port, args.command, b"E1")
                        if usage:
                            frame = build_frame(usage, time.time())
                            command(port, args.command, frame)
                            log(f"sent {frame.decode()}")
                    time.sleep(1)
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            if warned != msg:
                log(msg)
                warned = msg
            time.sleep(5)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", help="serial port, e.g. COM6 (auto-detected by default)")
    p.add_argument("--command", default="claude_meter", help="Flipper CLI command (claude_meter or codex_meter)")
    p.add_argument("--interval", type=int, default=120, help="seconds between usage reads (min 30)")
    p.add_argument("--once", action="store_true", help="print one frame and exit, no Flipper needed")
    p.add_argument("--log", help="write the log to this file (for windowless runs with pythonw)")
    a = p.parse_args()
    if a.log:
        log_path = Path(a.log)
        if log_path.exists() and log_path.stat().st_size > 1_000_000:
            log_path.unlink()  # keep it small: start over past 1 MB
        sys.stdout = sys.stderr = open(log_path, "a", encoding="utf-8", buffering=1)
    a.interval = max(30, a.interval)
    if a.once:
        print(build_frame(cached_usage(), time.time()).decode())
    else:
        try:
            run(a)
        except KeyboardInterrupt:
            pass
