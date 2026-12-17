"""Read Claude plan usage (the numbers /usage shows in Claude Code), renewing the login as needed.

Uses the OAuth login the Claude Code CLI keeps in ~/.claude/.credentials.json.
Adapted from cobanov/kota (MIT); token renewal added here.
"""
import datetime as dt
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

CREDENTIALS = Path.home() / ".claude" / ".credentials.json"
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
# Claude Code's public OAuth client. Not a documented API: the token host has moved
# over time, so try each known one.
OAUTH_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
TOKEN_URLS = ("https://platform.claude.com/v1/oauth/token",
              "https://console.anthropic.com/v1/oauth/token")
USER_AGENT = "kota-usb/1.0"


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def read_oauth() -> dict:
    data = json.loads(CREDENTIALS.read_text(encoding="utf-8"))
    if "claudeAiOauth" not in data:
        raise RuntimeError("no Claude login in ~/.claude/.credentials.json: run `claude` and /login once")
    return data["claudeAiOauth"]


def renew_token(stale_access: str) -> str:
    """Swap the refresh token for a new access token and save both back for Claude Code.

    Refresh tokens are single-use, so re-read the file first: if Claude Code already
    renewed it, use its token instead of burning the new refresh token.
    """
    oauth = read_oauth()
    if oauth.get("accessToken") != stale_access and oauth.get("expiresAt", 0) / 1000 > time.time() + 60:
        return oauth["accessToken"]
    refresh = oauth.get("refreshToken")
    if not refresh:
        raise RuntimeError("login has no refresh token: run `claude` and /login again")
    body = json.dumps({"grant_type": "refresh_token", "refresh_token": refresh,
                       "client_id": OAUTH_CLIENT_ID}).encode()
    last_error = None
    for url in TOKEN_URLS:
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json", "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                fresh = json.load(resp)
            break
        except urllib.error.HTTPError as e:
            last_error = f"{url} -> HTTP {e.code}"
            if e.code in (400, 401):  # refresh token rejected; another host won't help
                raise RuntimeError(f"login renewal rejected ({last_error}): run `claude` and /login again")
        except urllib.error.URLError as e:
            last_error = f"{url} -> {e.reason}"
    else:
        raise RuntimeError(f"login renewal failed: {last_error}")

    data = json.loads(CREDENTIALS.read_text(encoding="utf-8"))
    entry = data["claudeAiOauth"]
    entry["accessToken"] = fresh["access_token"]
    if fresh.get("refresh_token"):
        entry["refreshToken"] = fresh["refresh_token"]
    if fresh.get("expires_in"):
        entry["expiresAt"] = int((time.time() + fresh["expires_in"]) * 1000)
    tmp = CREDENTIALS.with_suffix(".kota-tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, CREDENTIALS)
    log("renewed Claude login")
    return entry["accessToken"]


def get_usage(token: str) -> dict:
    req = urllib.request.Request(USAGE_URL, headers={
        "Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)


def fetch_usage() -> dict:
    oauth = read_oauth()
    token = oauth["accessToken"]
    # Renew ahead of expiry, or after a 401, so this keeps working when Claude Code isn't running.
    if oauth.get("expiresAt") and oauth["expiresAt"] / 1000 < time.time() + 300:
        token = renew_token(token)
    try:
        return get_usage(token)
    except urllib.error.HTTPError as e:
        if e.code != 401:
            raise
        return get_usage(renew_token(token))


def seconds_until(iso: str | None, now: float) -> int:
    if not iso:
        return 0
    return max(0, int(dt.datetime.fromisoformat(iso).timestamp() - now))
