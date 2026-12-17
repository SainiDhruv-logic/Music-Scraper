#!/usr/bin/env python3
"""Inspect public TuneFree song pages for audio URLs exposed during normal browsing.

This tool observes ordinary browser requests, media elements and resource timing.
It does not download audio or bypass hotlink protection, authentication, signed URL
checks, CAPTCHAs, paywalls, DRM, rate limits, or any other access restriction.
Use only content you are authorized to access and reuse.
"""
import argparse
import asyncio
import csv
import json
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

AUDIO_EXTENSIONS = (".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac")
AUDIO_MIME_HINTS = ("audio/", "mpeg", "mp4a", "aac", "ogg", "opus", "wav", "flac")


def song_metadata(url):
    parts = unquote(urlparse(url).path).strip("/").split("/")
    if len(parts) >= 3 and parts[0].lower() == "song":
        return parts[1], "/".join(parts[2:])
    return "", ""


def is_audio(url, content_type=""):
    path = urlparse(url).path.lower()
    mime = (content_type or "").lower()
    return path.endswith(AUDIO_EXTENSIONS) or any(hint in mime for hint in AUDIO_MIME_HINTS)


async def inspect_page(browser, item, timeout_ms, settle_ms):
    url = item["url"]
    artist, title = song_metadata(url)
    result = {
        "artist": artist, "title": title, "page_url": url, "final_page_url": "",
        "page_status": None, "audio_url_count": 0, "audio_candidates": [],
        "result": "no_audio_request_observed", "notes": ""
    }
    context = await browser.new_context()
    page = await context.new_page()
    candidates = {}

    def record(candidate_url, source, content_type=""):
        if not candidate_url or not candidate_url.startswith(("http://", "https://")):
            return
        if not is_audio(candidate_url, content_type):
            return
        clean_url = candidate_url.split("#", 1)[0]
        entry = candidates.setdefault(clean_url, {
            "url": clean_url, "sources": [], "content_type": content_type or ""
        })
        if source not in entry["sources"]:
            entry["sources"].append(source)
        if content_type and not entry["content_type"]:
            entry["content_type"] = content_type

    page.on("request", lambda req: record(req.url, "browser_request"))
    page.on("response", lambda resp: record(
        resp.url, "network_response", resp.headers.get("content-type", "")
    ))
    try:
        response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        result["final_page_url"] = page.url
        result["page_status"] = response.status if response else None
        if response and response.status in (401, 403, 407, 429):
            result["result"] = "access_restricted_or_rate_limited"
            result["notes"] = "Stopped; no attempt was made to bypass the restriction."
            return result
        try:
            await page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 10000))
        except PlaywrightTimeoutError:
            pass
        await page.wait_for_timeout(settle_ms)

        media = await page.locator("audio, video").evaluate_all("""els => els.map(el => ({
          src: el.currentSrc || el.src || '',
          sources: Array.from(el.querySelectorAll('source')).map(s => s.src).filter(Boolean)
        }))""")
        for el in media:
            record(el.get("src"), "media_element")
            for src in el.get("sources", []):
                record(src, "media_source_element")

        resources = await page.evaluate("""() => performance.getEntriesByType('resource').map(e => ({
          name: e.name, initiatorType: e.initiatorType
        }))""")
        for entry in resources:
            record(entry["name"], "performance_resource:" + entry.get("initiatorType", "unknown"))

        result["audio_candidates"] = list(candidates.values())
        result["audio_url_count"] = len(candidates)
        if candidates:
            result["result"] = "audio_request_or_source_observed"
        else:
            result["notes"] = (
                "No audio URL or audio MIME response was observed. The player may require "
                "a normal user gesture, use a non-audio MIME stream, or expose no reusable "
                "direct file URL. No access-control bypass was attempted."
            )
    except PlaywrightTimeoutError:
        result["result"] = "navigation_timeout"
        result["notes"] = "Navigation timed out."
    except Exception as exc:
        result["result"] = "browser_error"
        result["notes"] = str(exc)[:500]
    finally:
        await context.close()
    return result


async def run(args):
    with open(args.sitemap_json, encoding="utf-8") as handle:
        sitemap = json.load(handle)
    songs, seen = [], set()
    for item in sitemap:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        parsed = urlparse(item["url"])
        if parsed.netloc.lower() not in ("tunefree.in", "www.tunefree.in"):
            continue
        if not parsed.path.startswith("/song/") or item["url"] in seen:
            continue
        seen.add(item["url"])
        songs.append(item)
    if args.limit:
        songs = songs[:args.limit]
    print(f"Found {len(songs)} unique TuneFree song pages.")
    results = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            for index, item in enumerate(songs, 1):
                print(f"[{index}/{len(songs)}] {item['url']}")
                row = await inspect_page(browser, item, args.timeout * 1000, args.settle_ms)
                results.append(row)
                print(f"  {row['result']} | candidates: {row['audio_url_count']}")
                await asyncio.sleep(args.delay)
        finally:
            await browser.close()
    prefix = Path(args.out)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path, csv_path = prefix.with_suffix(".json"), prefix.with_suffix(".csv")
    json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ["artist", "title", "page_url", "final_page_url", "page_status",
              "audio_url_count", "audio_candidates", "result", "notes"]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in results:
            flat = dict(row)
            flat["audio_candidates"] = json.dumps(row["audio_candidates"], ensure_ascii=False)
            writer.writerow(flat)
    print(f"Checked: {len(results)} | audio candidates observed: {sum(x['audio_url_count'] for x in results)}")
    print(f"JSON: {json_path}\nCSV: {csv_path}")


def main():
    parser = argparse.ArgumentParser(description="Inspect public TuneFree song pages.")
    parser.add_argument("sitemap_json", help="JSON array containing sitemap objects with url fields")
    parser.add_argument("--out", default="results/tunefree_scan")
    parser.add_argument("--limit", type=int, default=10, help="Maximum pages; 0 means all")
    parser.add_argument("--timeout", type=int, default=25)
    parser.add_argument("--settle-ms", type=int, default=5000)
    parser.add_argument("--delay", type=float, default=1.5)
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be zero or greater")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
