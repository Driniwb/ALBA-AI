"""Explicit, bounded public web search through Tavily. No arbitrary URL fetching."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
import re
from urllib.parse import urlsplit

import requests
from privacy_guard import scan_text_fields

SEARCH_MODES = ("Legal research", "Web search", "Auto", "Normal chat")
TRACE_HEADING = "**Web search sources (Tavily excerpts; not legal-status verification)**"
AUTO = re.compile(
    r"(?i)\b(?:search|look up|find|latest|current|today|recent|online|web|"
    r"k[eë]rko\w*|gjej\w*|aktual\w*|sot|internet|praktik\w*|"
    r"krahas\w*|transpozim\w*|jurisprudenc\w*|raport\w*)\b"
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

    def evidence(self) -> str:
        if not self.sources:
            return ""
        return "\n\n".join(
            f"[W{i}] {s.title}\nURL: {s.url}\nExcerpt: {s.excerpt}"
            for i, s in enumerate(self.sources, 1)
        )[:7500]

    def trace(self) -> str:
        if not self.sources:
            return ("\n\n**Web search limitation:** " + self.limitation
                    if self.limitation else "")
        return (
            "\n\n---\n" + TRACE_HEADING
            + "\nChecked: " + self.checked_at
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

def search_web(question: str, *, api_key: str, post=None) -> WebSearch:
    out = WebSearch(checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    query = public_query(question)
    if not query:
        out.limitation = "Use a short, public, standalone search question (max 400 characters; no attachments)."
        return out
    if not api_key:
        out.limitation = "Tavily is not configured. Add TAVILY_API_KEY in Streamlit Secrets."
        return out
    if os.getenv("ALBA_HEADLESS_TEST") == "1" and post is None:
        out.limitation = "Live web search is disabled in headless tests."
        return out
    try:
        response = (post or requests.post)(
            "https://api.tavily.com/search",
            headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
            json={"query": query, "search_depth": "basic", "max_results": MAX_RESULTS,
                  "topic": "general", "include_answer": False,
                  "include_raw_content": False, "include_images": False,
                  "auto_parameters": False},
            timeout=(5, 22), allow_redirects=False,
        )
        if response.status_code != 200:
            out.limitation = f"Tavily search unavailable (HTTP {response.status_code})."
            return out
        data = response.json()
        rows = data.get("results", []) if isinstance(data, dict) else []
        seen = set()
        for row in rows[:MAX_RESULTS] if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            url = safe_url(row.get("url"))
            title = re.sub(r"[\[\]<>*\\\r\n]", " ", str(row.get("title") or ""))[:120].strip()
            excerpt = str(row.get("content") or "").strip()[:850]
            if not url or url in seen or not title or not excerpt:
                continue
            # Drop results containing detected sensitive data rather than sending them to the model.
            if scan_text_fields(title, url, excerpt, public_legal=True).blocked:
                continue
            seen.add(url)
            out.sources.append(WebSource(title, url, excerpt))
        if not out.sources:
            out.limitation = "No usable public search excerpts were returned."
    except (requests.RequestException, ValueError, TypeError, KeyError):
        out.limitation = "Tavily search could not be completed."
    return out

def saved_web_sources(messages: list[dict]) -> list[dict[str, str]]:
    """Display only web trace entries, separately from official source traces."""
    found = []
    seen = set()
    for item in reversed(messages):
        if item.get("role") != "assistant":
            continue
        text = item.get("content", "")
        if not isinstance(text, str) or TRACE_HEADING not in text:
            continue
        block = text.rsplit(TRACE_HEADING, 1)[1].split("\n\n---", 1)[0]
        for label, raw in re.findall(r"(?m)^- \[(W\d+: [^\]\n]+)\]\((https://[^)\s]+)\)$", block):
            url = safe_url(raw)
            if url and url not in seen:
                seen.add(url)
                found.append({"label": label, "url": url})
                if len(found) >= MAX_RESULTS:
                    return found
    return found
