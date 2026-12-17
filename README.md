# TuneFree Audio URL Inspector

A small Playwright-based inspector that checks TuneFree song pages for audio URLs already exposed during ordinary browser loading.

## What it does

- Reads a JSON sitemap array containing objects with a `url` field.
- Checks TuneFree `/song/` pages sequentially in Chromium.
- Records audio-like browser requests, audio MIME responses, standard audio/video element sources, and performance resource entries.
- Produces JSON and CSV reports.

## What it does not do

It does not download songs or bypass hotlink protection, authentication, signed-link checks, CAPTCHAs, paywalls, DRM, rate limits, or other access restrictions. A URL appearing in the report is only an observed browser request/source; it is not proof that the URL is reusable or that redistribution is permitted. Use only content you are authorized to access and reuse.

## GitHub Actions

1. Add your sitemap JSON file to the repository root. The expected default filename is `tunefree.in-sitemap-urls.json`.
2. Open **Actions → TuneFree public audio inspection → Run workflow**.
3. Keep the first test small (default: 10 pages).
4. After the run, download the artifact named `tunefree-audio-inspection-results` for the JSON and CSV reports.

The workflow is manual only; it does not scan the site automatically on every push. It processes pages sequentially with a delay.

## Run locally

Python 3.10+ is recommended.

```bash
python -m pip install -r requirements.txt
python -m playwright install chromium
python tunefree_audio_discovery.py tunefree.in-sitemap-urls.json --limit 10
```

Use `--limit 0` only when you intentionally want to inspect every song page. Start with a small batch.

## Result interpretation

- `audio_request_or_source_observed`: at least one audio-like URL/MIME response was observed by the browser.
- `no_audio_request_observed`: no matching audio URL/MIME response was seen; this does not prove that the site has no audio.
- `access_restricted_or_rate_limited`: the page returned a restriction/rate-limit status and the inspector stopped.
- `navigation_timeout` / `browser_error`: the page could not be inspected successfully.
