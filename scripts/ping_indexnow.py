#!/usr/bin/env python3
"""Submit updated URLs to IndexNow (Bing, Yandex, Seznam, Naver) for instant crawl/index."""

import json
import os
import sys
import requests

INDEXNOW_KEY = "e14a72d9b4c0423188d3e915fa276e01"
HOST = "www.wickedbostonevents.com"
KEY_LOCATION = f"https://{HOST}/{INDEXNOW_KEY}.txt"

URLS = [
    f"https://{HOST}/",
    f"https://{HOST}/free-this-weekend/",
    f"https://{HOST}/cambridge-events-tonight/",
    f"https://{HOST}/live-music-somerville/",
    f"https://{HOST}/board-games/",
    f"https://{HOST}/today/",
    f"https://{HOST}/this-weekend/",
    f"https://{HOST}/boston/",
    f"https://{HOST}/cambridge/",
    f"https://{HOST}/somerville/",
    f"https://{HOST}/music/",
    f"https://{HOST}/comedy/",
    f"https://{HOST}/free/",
]


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_URLS = 10000  # IndexNow's limit for one request


def new_event_urls(limit):
    """Event pages that weren't in the live sitemap before this deploy (event_pages writes the list
    during the build), so search engines hear about new events within hours."""
    try:
        with open(os.path.join(ROOT, ".cache", "indexnow_new_urls.txt"), encoding="utf-8") as f:
            urls = [u.strip() for u in f if u.strip()]
    except OSError:
        return []
    return [u for u in urls if u.startswith(f"https://{HOST}/")][:max(limit, 0)]


def build_payload():
    return {
        "host": HOST,
        "key": INDEXNOW_KEY,
        "keyLocation": KEY_LOCATION,
        "urlList": URLS + new_event_urls(MAX_URLS - len(URLS)),
    }


def ping_indexnow():
    payload = build_payload()
    headers = {"Content-Type": "application/json; charset=utf-8"}

    endpoints = [
        "https://api.indexnow.org/IndexNow",
        "https://www.bing.com/IndexNow",
    ]

    for ep in endpoints:
        try:
            res = requests.post(ep, json=payload, headers=headers, timeout=10)
            print(f"IndexNow [{ep}]: HTTP {res.status_code}")
        except Exception as e:
            print(f"IndexNow [{ep}] failed: {e}")


if __name__ == "__main__":
    ping_indexnow()
