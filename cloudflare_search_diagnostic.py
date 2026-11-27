"""One explicit diagnostic for Cloudflare AI Gateway's Ceramic web search."""
from __future__ import annotations

import re
import requests
from urllib.parse import urlsplit
from web_search import safe_url
from privacy_guard import scan_text_fields

TEST_QUERY = "EUR-Lex Directive 2019/520 electronic road toll systems interoperability"
DOCS = "https://developers.cloudflare.com/web-search/how-to-use/"

def run_cloudflare_search_test(account_id: str, token: str, *, post=None) -> dict:
    """One fixed public query, no user chat data, no automatic retries."""
    if not account_id or not token:
        return {"ok": False, "message": "Cloudflare credentials missing.", "results": []}
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", account_id):
        return {"ok": False, "message": "Invalid Cloudflare account identifier.", "results": []}
    try:
        response = (post or requests.post)(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/websearch/",
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            json={"query": TEST_QUERY, "provider": "ceramic", "limit": 5,
                  "options": {"gateway": {"id": "default"}}},
            timeout=(5, 25), allow_redirects=False,
        )
        status = response.status_code
        if status != 200:
            hints = {401: "Check API token.", 403: "Check Workers AI Read and AI Gateway Read permissions.",
                     402: "Check AI Gateway credits or billing.", 429: "Rate or quota limit.",
                     400: "Check default gateway configuration and credits."}
            return {"ok": False, "message": f"HTTP {status}. " + hints.get(status, "Search unavailable."), "results": []}
        data = response.json()
        if isinstance(data, dict) and isinstance(data.get("result"), dict):
            data = data["result"]
        rows = data.get("items", []) if isinstance(data, dict) else []
        results = []
        for row in rows[:5] if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            url = safe_url(row.get("url"))
            title = str(row.get("title") or "").strip()[:160]
            description = str(row.get("description") or "").strip()[:400]
            if not url or not title or not description or scan_text_fields(title, url, description, public_legal=True).blocked:
                continue
            results.append({"title": title, "url": url, "description": description})
        official = any(urlsplit(x["url"]).hostname == "eur-lex.europa.eu" for x in results)
        return {"ok": bool(results), "message": f"HTTP 200; {len(results)} usable results; EUR-Lex result: {'yes' if official else 'no'}.",
                "results": results}
    except (requests.RequestException, ValueError, TypeError, KeyError):
        return {"ok": False, "message": "Could not complete the search request.", "results": []}
