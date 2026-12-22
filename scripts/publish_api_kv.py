"""Publish the api/v1 day files (see export_api.py) to the Cloudflare KV namespace the MCP
connector and Notion Worker read, so they update without a Pages deploy.

Keys: "<city>:index" and "<city>:day:YYYY-MM-DD". Day keys expire after 4 days, so dates that
drop out of the window clean themselves up. One bulk request per run (about 22 keys a city).

Environment:
  CLOUDFLARE_API_TOKEN   token with Workers KV Storage: Edit
  CLOUDFLARE_ACCOUNT_ID  defaults to the sites' account
  EVENTS_KV_NAMESPACE    defaults to the EVENTS_API namespace

Usage (after `python server.py export html index.html`):
  python scripts/publish_api_kv.py --city nyc          # or --city boston
  python scripts/publish_api_kv.py --city nyc --dry-run
"""
import argparse
import glob
import json
import os
import sys

import requests

ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "918a87c1185dfe7cc3e869d35cb3ff7a")
NAMESPACE_ID = os.environ.get("EVENTS_KV_NAMESPACE", "fca3e9db46694a69a7661f36d6f26e0f")
DAY_TTL = 4 * 24 * 3600


def kv_pairs(api_dir, city):
    pairs = []
    with open(os.path.join(api_dir, "index.json"), encoding="utf-8") as f:
        index = json.load(f)
    if index.get("city") != city:
        raise SystemExit(f"{api_dir}/index.json is for {index.get('city')!r}, not {city!r}")
    pairs.append({"key": f"{city}:index", "value": json.dumps(index, ensure_ascii=False, separators=(",", ":"))})
    for path in sorted(glob.glob(os.path.join(api_dir, "days", "*.json"))):
        day = os.path.basename(path)[:-5]
        with open(path, encoding="utf-8") as f:
            pairs.append({"key": f"{city}:day:{day}", "value": f.read(), "expiration_ttl": DAY_TTL})
    return pairs


def publish(pairs, token, session=None):
    s = session or requests.Session()
    url = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/storage/kv/namespaces/{NAMESPACE_ID}/bulk"
    r = s.put(url, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
              data=json.dumps(pairs), timeout=60)
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code in (401, 403) or any(e.get("code") in (10000, 9109) for e in body.get("errors") or []):
        raise PermissionError("The CLOUDFLARE_API_TOKEN can't write to Workers KV. To refresh the AI event search "
                              "(MCP) data automatically, edit that token in Cloudflare (My Profile > API Tokens) and add "
                              "the permission Account > Workers KV Storage > Edit. The site itself is unaffected.")
    if r.status_code >= 400 or not body.get("success", False):
        raise RuntimeError(f"KV bulk write failed: HTTP {r.status_code} {str(body.get('errors') or r.text)[:300]}")
    return body


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", required=True, choices=["nyc", "boston"])
    ap.add_argument("--api-dir", default=os.path.join("api", "v1"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    pairs = kv_pairs(a.api_dir, a.city)
    size = sum(len(p["value"].encode()) for p in pairs)
    print(f"{a.city}: {len(pairs)} keys, {size / 1e6:.1f} MB")
    if a.dry_run:
        return 0
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not token:
        print("CLOUDFLARE_API_TOKEN not set; nothing published.")
        return 1
    try:
        publish(pairs, token)
    except PermissionError as e:
        print(f"::warning title=AI event search not refreshed::{e}")
        return 2
    print("published to KV")
    return 0


if __name__ == "__main__":
    sys.exit(main())
