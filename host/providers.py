"""Usage providers for the floater: each tool with a rolling usage limit.

A provider has an id, a display name and read(), which returns a list of windows:
    {"label": "Session", "pct": 0-100, "reset": unix time or None}
To add a tool, write a read function and add it to PROVIDERS.
"""
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from claude_usage import cached_usage


def _iso_to_epoch(iso):
    import datetime as dt
    return dt.datetime.fromisoformat(iso).timestamp() if iso else None


def read_claude():
    usage = cached_usage(max_age=150)  # the Flipper bridge refreshes it every 120 s
    out = []
    for key, label in (("five_hour", "Session"), ("seven_day", "Week")):
        w = usage.get(key)
        if w and w.get("utilization") is not None:
            out.append({"label": label, "pct": float(w["utilization"]),
                        "reset": _iso_to_epoch(w.get("resets_at"))})
    if not out:
        raise RuntimeError("Claude returned no usage windows")
    return out


_codex_path = None


def find_codex():
    """codex.exe from PATH, or the one inside the Codex desktop app."""
    global _codex_path
    if _codex_path:
        return _codex_path
    found = shutil.which("codex.exe") or shutil.which("codex")
    if found and not found.lower().endswith((".cmd", ".bat")):
        _codex_path = found
        return found
    if os.name == "nt":
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "(Get-AppxPackage -Name OpenAI.Codex).InstallLocation"],
                           capture_output=True, text=True, timeout=15,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        for line in r.stdout.splitlines():
            p = Path(line.strip()) / "app/resources/codex.exe"
            if line.strip() and p.is_file():
                _codex_path = str(p)
                return _codex_path
    raise RuntimeError("Codex not found (install the Codex app or CLI)")


def _window_label(mins, fallback):
    if not mins:
        return fallback
    if mins <= 600:
        return "Session" if mins == 300 else f"{round(mins / 60)}h"
    return "Week" if mins == 10080 else f"{round(mins / 1440)}d"


def read_codex():
    """Ask `codex app-server` (JSON-RPC over stdio) for the account's rate limits."""
    proc = subprocess.Popen([find_codex(), "app-server"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    timer = threading.Timer(25, proc.kill)
    timer.start()
    try:
        def send(msg):
            proc.stdin.write((json.dumps(msg) + "\n").encode())
            proc.stdin.flush()

        def call(rid, method, params=None):
            send({"id": rid, "method": method, "params": params or {}})
            for raw in proc.stdout:
                msg = json.loads(raw)
                if msg.get("id") == rid and "method" not in msg:
                    if "error" in msg:
                        raise RuntimeError(f"Codex error: {msg['error'].get('message', 'unknown')}; run codex login")
                    return msg["result"]
                if "id" in msg and "method" in msg:  # server request we don't handle
                    send({"id": msg["id"], "error": {"code": -32601, "message": "Unsupported"}})
            raise RuntimeError("Codex app-server closed")

        call(1, "initialize", {"clientInfo": {"name": "kota_floater", "version": "1.0.0"}})
        send({"method": "initialized", "params": {}})
        result = call(2, "account/rateLimits/read")
    finally:
        timer.cancel()
        try:
            proc.stdin.close()
            proc.wait(3)
        except Exception:
            proc.kill()

    limits = (result.get("rateLimitsByLimitId") or {}).get("codex") or result.get("rateLimits")
    if not limits:
        raise RuntimeError("no Codex limits: sign in to Codex with a ChatGPT account")
    out = []
    for key, fallback in (("primary", "Session"), ("secondary", "Week")):
        w = limits.get(key)
        if w and w.get("usedPercent") is not None:
            out.append({"label": _window_label(w.get("windowDurationMins"), fallback),
                        "pct": float(w["usedPercent"]),
                        "reset": float(w["resetsAt"]) if w.get("resetsAt") else None})
    if not out:
        raise RuntimeError("Codex returned no usage windows")
    return out


PROVIDERS = {
    "claude": ("Claude", read_claude),
    "codex": ("Codex", read_codex),
}


if __name__ == "__main__":
    for pid, (name, read) in PROVIDERS.items():
        try:
            for w in read():
                left = int(w["reset"] - time.time()) if w["reset"] else None
                print(f"{name:7} {w['label']:8} {w['pct']:5.1f}%  resets in {left}s")
        except Exception as e:
            print(f"{name:7} ERROR {e}")
