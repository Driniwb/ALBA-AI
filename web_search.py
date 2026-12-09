"""Explicit, bounded public web search through Exa and Parallel. No arbitrary URL fetching."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
import re
from urllib.parse import urlsplit

import requests
from privacy_guard import scan_text_fields

SEARCH_MODES = ("Auto", "Web search", "Legal research", "Normal chat")
TRACE_HEADING = "**Web search sources (excerpts; not legal-status verification)**"
LEGACY_HEADING = "**Web search sources (Tavily excerpts; not legal-status verification)**"
PROVIDERS = ("Exa", "Parallel")
AUTO = re.compile(
    r"(?i)\b(?:search|look up|find|latest|current|today|recent|online|web|"
    r"k[eë]rko\w*|gjej\w*|aktual\w*|sot|internet|praktik\w*|"
    r"krahas\w*|transpozim\w*|transpoz\w*|jurisprudenc\w*|raport\w*|"
    r"identifiko\w*|p[eë]rafr\w*|direktiv\w*|directive|regulation|rregullor\w*|ligj\w*|law|vkm|burim\w*)\b"
)
MAX_QUERY = 400
MAX_RESULTS = 5

@dataclass(frozen=True)
class WebSource:
    title: str
    url: str
    excerpt: str

@dataclass
class WebSearch:
    sources: list[WebSource] = field(default_factory=list)
    checked_at: str = ""
    limitation: str = ""
    provider: str = ""

    def evidence(self) -> str:
        if not self.sources:
            return ""
        return "\n\n".join(
            f"[W{i}] {s.title}\nURL: {s.url}\nExcerpt: {s.excerpt}"
            for i, s in enumerate(self.sources, 1)
        )[:7500]

    def trace(self) -> str:
        if not self.sources:
            return ("\n\n**Web search limitation (" + (self.provider or "not selected") + "):** " + self.limitation
                    if self.limitation else "")
        return (
            "\n\n---\n" + TRACE_HEADING
            + "\nProvider: " + self.provider + "\nChecked: " + self.checked_at
            + "\n" + "\n".join(
                f"- [W{i}: {s.title}]({s.url})"
                for i, s in enumerate(self.sources, 1)
            )
        )

def wants_web(mode: str, question: str) -> bool:
    return mode == "Web search" or (mode == "Auto" and bool(AUTO.search(question)))

def public_query(question: str) -> str:
    # Do not derive a search query from uploads, prior chat turns or long drafts.
    # The user chooses Web search/Auto and sees the external-provider notice.
    if not isinstance(question, str) or "[PUBLIC DOCUMENT EXCERPT:" in question:
        return ""
    q = question.strip()
    if not q or len(q) > MAX_QUERY or "\n" in q or "\r" in q:
        return ""
    if scan_text_fields(q, public_legal=True).blocked:
        return ""
    return q

def safe_url(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 800:
        return ""
    if re.search(r"[\s<>\[\]()\"'\\]", value):
        return ""
    try:
        parts = urlsplit(value)
        if (parts.scheme != "https" or not parts.hostname or parts.username
                or parts.password or parts.port not in (None, 443)
                or "." not in parts.hostname or parts.hostname.endswith((".local", ".internal"))):
            return ""
    except ValueError:
        return ""
    return value

def choose_provider(preference: str, question: str, *, exa_key: str, parallel_key: str) -> str:
    """One provider only; no automatic paid retry or cross-provider fallback."""
    if preference in PROVIDERS:
        return preference
    if parallel_key and re.search(r"(?i)\b(?:compar\w*|krahas\w*|praktik\w*|transpozim\w*|implementation|member states)\b", question):
        return "Parallel"
    return "Exa" if exa_key or not parallel_key else "Parallel"


def parallel_query(question: str) -> str:
    # Build a compact keyword query without another model request.
    stop = {"please", "find", "search", "the", "a", "an", "of", "and", "for", "in",
            "what", "is", "are", "how", "me", "about", "kërko", "kerko", "gjej",
            "më", "me", "për", "per", "në", "ne", "dhe", "të", "te", "cilat"}
    words = question.split()
    selected = [w for w in words if w.strip("?,.!:;").casefold() not in stop]
    return " ".join((selected or words)[:24])[:200]


def search_web(question: str, *, api_key: str, provider: str = "Exa", post=None) -> WebSearch:
    out = WebSearch(checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    provider=provider if provider in PROVIDERS else "")
    query = public_query(question)
    if not query:
        out.limitation = "Use a short, public, standalone search question (max 400 characters; no attachments)."
        return out
    if provider not in PROVIDERS:
        out.limitation = "Unsupported search provider."
        return out
    if not api_key:
        out.limitation = f"{provider} is not configured in Streamlit Secrets."
        return out
    if os.getenv("ALBA_HEADLESS_TEST") == "1" and post is None:
        out.limitation = "Live web search is disabled in headless tests."
        return out
    if provider == "Exa":
        endpoint = "https://api.exa.ai/search"
        body = {"query": query, "type": "lite", "numResults": MAX_RESULTS,
                "contents": {"highlights": True}}
    else:
        endpoint = "https://api.parallel.ai/v1/search"
        body = {"objective": "Find public primary or authoritative sources relevant to: " + query,
                "search_queries": [parallel_query(query)], "mode": "fast",
                "advanced_settings": {"max_results": MAX_RESULTS}}
    try:
        response = (post or requests.post)(
            endpoint, headers={"x-api-key": api_key, "Content-Type": "application/json"},
            json=body, timeout=(5, 22), allow_redirects=False,
        )
        if response.status_code != 200:
            out.limitation = f"{provider} search unavailable (HTTP {response.status_code}). No other provider was called."
            return out
        data = response.json()
        rows = data.get("results", []) if isinstance(data, dict) else []
        seen = set()
        for row in rows[:MAX_RESULTS] if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            url = safe_url(row.get("url"))
            title = re.sub(r"[\[\]<>*\\\r\n]", " ", str(row.get("title") or ""))[:120].strip()
            parts = row.get("highlights" if provider == "Exa" else "excerpts", [])
            excerpt = " ".join(x for x in parts if isinstance(x, str)) if isinstance(parts, list) else ""
            if not excerpt and provider == "Exa" and isinstance(row.get("text"), str):
                excerpt = row["text"]
            excerpt = excerpt.strip()[:850]
            if not url or url in seen or not title or not excerpt:
                continue
            if scan_text_fields(title, url, excerpt, public_legal=True).blocked:
                continue
            seen.add(url)
            out.sources.append(WebSource(title, url, excerpt))
        if not out.sources:
            out.limitation = "No usable public search excerpts were returned."
    except (requests.RequestException, ValueError, TypeError, KeyError):
        out.limitation = f"{provider} search could not be completed."
    return out

def saved_web_sources(messages: list[dict]) -> list[dict[str, str]]:
    """Display only web trace entries, separately from official source traces."""
    found = []
    seen = set()
    for item in reversed(messages):
        if item.get("role") != "assistant":
            continue
        text = item.get("content", "")
        if not isinstance(text, str):
            continue
        heading = TRACE_HEADING if TRACE_HEADING in text else LEGACY_HEADING
        if heading not in text:
            continue
        block = text.rsplit(heading, 1)[1].split("\n\n---", 1)[0]
        for label, raw in re.findall(r"(?m)^- \[(W\d+: [^\]\n]+)\]\((https://[^)\s]+)\)$", block):
            url = safe_url(raw)
            if url and url not in seen:
                seen.add(url)
                found.append({"label": label, "url": url})
                if len(found) >= MAX_RESULTS:
                    return found
    return found
