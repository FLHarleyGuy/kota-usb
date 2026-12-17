# Kota USB

Your Claude Code plan usage on a Flipper Zero, over a USB cable. No Bluetooth.

The Flipper shows the two limits `/usage` shows in Claude Code: the 5-hour session
window and the weekly window, each with a live countdown to its reset. A small
companion on your PC reads the numbers every two minutes and sends them to the
Flipper through its USB serial console.

No Flipper? The [desktop floater](#desktop-floater-no-flipper-needed) shows the
same meters in a small always-on-top window, for Claude Code and Codex.

This is a USB-only take on [cobanov/kota](https://github.com/cobanov/kota), which
does the same thing over Bluetooth LE. Kota's Bluetooth link can be unreliable on
Windows. If that's your situation, use this one. If Bluetooth works for you
(it does well on a Mac), use the original.

## What's different from Kota

- **USB instead of Bluetooth.** The Flipper app registers a `claude_meter` CLI
  command, and the PC sends it one line per update over the USB serial port.
  It has no Bluetooth code, so the Flipper's normal Bluetooth is not touched.
- **Login renewal.** Claude Code's login token lasts a few hours and Claude Code
  only renews it while it runs. Kota USB renews it itself and saves the new token
  back where Claude Code reads it, so the display keeps working when Claude Code
  hasn't been opened all day.
- **Windows helpers.** One-time setup, a launcher, and a start-at-sign-in option
  that runs without a window.

The Flipper app is based on [Codex Monitor](https://github.com/kamylwnb/codex-monitor)
by Dr. Mosfet, which added a USB mode to Kota's design for OpenAI Codex limits.

## Requirements

- A Flipper Zero on official firmware 1.5.x (built against API 88.2).
- Windows with Python 3.10 or newer. Linux and macOS should work with the same
  Python script but haven't been tested.
- The [Claude Code CLI](https://claude.com/claude-code), signed in with a Claude
  subscription account (`claude`, then `/login`). The Claude desktop app keeps its
  login elsewhere, so the CLI sign-in is needed even if you use the desktop app.

## Install

**1. Flipper app.** Either copy `claude_meter.fap` from the
[latest release](../../releases/latest) to `SD Card/apps/USB/` with qFlipper, or
build and install it yourself over USB:

```powershell
pip install ufbt
cd flipper
ufbt update --channel release
ufbt launch
```

It appears as **Apps > USB > Claude Monitor**.

**2. PC companion.** In the repo folder:

```powershell
powershell -ExecutionPolicy Bypass -File windows\setup.ps1
```

Then open Claude Monitor on the Flipper and either double-click
`windows\Start Kota USB.cmd` (a window shows each update), or start it at every
sign-in, without a window:

```powershell
powershell -ExecutionPolicy Bypass -File windows\install-startup.ps1
```

Its log goes to `kota_usb.log`. To undo, run the same script with `-Remove`.

Close qFlipper and any lab.flipper.net tab while it runs: only one program can
use the Flipper's serial port at a time. The companion finds the Flipper by
itself. If you have more than one plugged in, pass `--port COM6` (or similar).

To check your login without a Flipper:

```powershell
.venv\Scripts\python.exe host\kota_usb.py --once
```

## On the Flipper

- **OK:** refresh now.
- **Left / Right:** switch between percent left and percent used.
- **Back:** exit.

The header shows `OFFLINE` (no PC), `LINKED` (PC found, no numbers yet), `LIVE`,
`STALE` (no update for over 5 minutes) or `API ERROR` (the PC couldn't read your
usage; check the Claude login). The backlight stays on while the app is open.

## Desktop floater (no Flipper needed)

A small window that shows the same meters on your desktop, for Claude and Codex.

```powershell
.\windows\install-floater.ps1
```

That puts it on the Desktop and in startup and opens it. Drag it anywhere; the
position is remembered. Right-click it for:

- **Show:** pick which tools to display (Claude, Codex).
- **Always on top**, **Opacity**, **Refresh now** (or double-click) and **Exit**.

Bars turn amber at 70% and red at 90%. The dot next to each name is green when
the numbers are fresh, amber when they're stale and red when the last read
failed. `install-floater.ps1 -Remove` takes it away again.

Codex limits come from `codex app-server`, from the Codex CLI or the Codex
desktop app, signed in with a ChatGPT account. To add another tool, write a read
function in `host/providers.py` and list it in `PROVIDERS`.

The usage endpoint answers too many requests with HTTP 429, so the bridge and the
floater share one Claude reading through `~/.kota-usb/claude_usage.json` instead
of each asking separately.

## How it works

```
Claude Code login ──> kota_usb.py (PC) ──USB serial──> Claude Monitor (Flipper)
```

- `host/claude_usage.py` reads the OAuth login in `~/.claude/.credentials.json`
  and asks Anthropic for your plan usage, the same numbers `/usage` shows. When
  the token is about to expire, or is refused, it renews it and saves the result.
- `host/kota_usb.py` opens the Flipper's serial port and types CLI commands:
  - `claude_meter poll` gets `METER READY`, or `METER R` once OK was pressed.
  - `claude_meter Q1 <s%> <s_reset_s> 300 <w%> <w_reset_s> 10080` sends the
    numbers, with `-1` for a window that isn't available.
  - `claude_meter E1` reports that usage couldn't be read.
- The Flipper app draws the meters and counts the resets down between updates.

The Flipper app speaks the same protocol as Codex Monitor, so
`kota_usb.py --command codex_meter` also drives Codex Monitor with Claude numbers.

Your login never leaves your PC. The Flipper only receives percentages and timers.

## Caveats

- The usage endpoint and the token renewal are the ones Claude Code itself uses.
  They are not documented public APIs and may change. If renewal stops working,
  the log says so and the Flipper keeps showing the last numbers it got. Run
  `claude` and `/login` again to recover.
- Renewal replaces the refresh token Claude Code stores (they're single-use), and
  writes the new one back to the same file. If Claude Code and Kota USB renew at
  the same moment, one of them can be signed out; `/login` fixes it.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Credits and license

MIT. Built on [Kota](https://github.com/cobanov/kota) by Mert Cobanov (MIT, see
`LICENSE-Kota`) and [Codex Monitor](https://github.com/kamylwnb/codex-monitor) by
Dr. Mosfet (MIT, see `LICENSE-CodexMonitor`). The menu icon comes from Kota.

Not affiliated with or endorsed by Anthropic or Flipper Devices.
