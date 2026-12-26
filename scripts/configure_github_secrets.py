"""Set encrypted GitHub Actions secrets from local environment variables.

Usage: GH_TOKEN=... GMAIL_USERNAME=... GMAIL_APP_PASSWORD=... \
       MONITOR_RECIPIENTS=... python scripts/configure_github_secrets.py

Requires PyNaCl (pip install pynacl). Nothing is written to disk or printed.
"""
from __future__ import annotations

import base64
import json
import os
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from nacl import encoding, public


REPO = os.getenv("GITHUB_REPOSITORY", "erwa9962/-")
API = f"https://api.github.com/repos/{REPO}/actions/secrets"


def call(url: str, token: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(url, data=data, method=method, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "valuation-monitor-setup", "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=30) as resp:
            body = resp.read().decode()
            return resp.status, json.loads(body) if body else {}
    except HTTPError as exc:
        return exc.code, {"message": exc.read().decode()[:300]}


def main() -> int:
    token = os.environ["GH_TOKEN"]
    status, key = call(f"{API}/public-key", token)
    if status != 200 or "key" not in key:
        print("Unable to read Actions public key", status, key); return 1
    public_key = public.PublicKey(key["key"].encode(), encoding.Base64Encoder())
    wanted = {"GMAIL_USERNAME": os.environ["GMAIL_USERNAME"], "GMAIL_APP_PASSWORD": os.environ["GMAIL_APP_PASSWORD"], "MONITOR_RECIPIENTS": os.environ["MONITOR_RECIPIENTS"]}
    failed = False
    for name, value in wanted.items():
        encrypted = base64.b64encode(public.SealedBox(public_key).encrypt(value.encode(), encoding.RawEncoder())).decode()
        status, body = call(f"{API}/{name}", token, "PUT", {"encrypted_value": encrypted, "key_id": key["key_id"]})
        print(name, "stored" if status in (201, 204) else f"FAILED {status} {body}")
        failed |= status not in (201, 204)
    status, listing = call(API, token)
    if status == 200:
        print("Configured secret names:", ", ".join(sorted(x["name"] for x in listing.get("secrets", []))))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
