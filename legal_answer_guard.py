"""Conservative evidence gate for identified EU/Albanian acts in the live chat."""
from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit
from official_research import detect_reference

# Also recognise common references not yet supported by the official resolver.
_EU = re.compile(r"(?i)\b(?:directive|direktiv\w*|regulation|rregullor\w*|decision|vendim\w*)\s*(?:\((?:EU|EC|BE|KE)\)\s*)?(?:nr\.?\s*|no\.?\s*)?(\d{1,4})\s*/\s*(\d{1,4})")
_AL = re.compile(r"(?i)\b(?:ligj\w*|law|vkm)\s*(?:nr\.?\s*|no\.?\s*)?(\d{1,5})\s*/\s*((?:19|20)\d{2})")
_SQ = re.compile(r"(?i)[ëç]|\b(?:ligj\w*|direktiv\w*|gjej|krahas\w*|identifiko|shqip\w*|shpjego|vkm|neni|rregullor\w*)\b")
_OFFICIAL_HOSTS = {"eur-lex.europa.eu", "data.europa.eu", "op.europa.eu", "qbz.gov.al", "www.qbz.gov.al"}

def explicit_reference(question: str, history=None):
    reference = detect_reference(question, history or [])
    if reference:
        return reference
    match = _AL.search(question)
    if match:
        return ("ligj", match.group(1), match.group(2))
    match = _EU.search(question)
    if match:
        return ("eu_other", match.group(1), match.group(2))
    return None

def _identity_patterns(ref):
    kind, number, year = ref
    if kind == "eu":
        y, n = number[1:5], str(int(number[6:]))
        return [re.escape(number), rf"\b{y}\s*/\s*0*{n}\b", rf"/dir/{y}/0*{n}/"]
    if kind == "eu_other":
        return [rf"\b{re.escape(number)}\s*/\s*{re.escape(year)}\b"]
    if kind == "eli":
        return [re.escape(number)]
    return [rf"\b{re.escape(number)}\s*/\s*{re.escape(year)}\b", rf"/{re.escape(year)}/\d{{2}}/\d{{2}}/{re.escape(number)}(?:/|$)"]

def _matches(value, patterns):
    return any(re.search(pattern, value, re.I) for pattern in patterns)

def legal_evidence_gap(question, history, bundle, web):
    """Return a deterministic limitation instead of guessing a named act.

    This is an identity/evidence threshold, not a certification of the text,
    current legal status, or completeness. A link alone is not evidence.
    Supplied attachments follow the separate document workflow.
    """
    if "[PUBLIC DOCUMENT EXCERPT:" in question:
        return None
    reference = explicit_reference(question, history)
    if not reference:
        return None
    patterns = _identity_patterns(reference)
    for source in bundle.sources:
        if source.status == "retrieved_text" and _matches(unquote(source.url + " " + source.label), patterns) and bundle.evidence.strip():
            return None
    for source in web.sources if web else []:
        try:
            host = urlsplit(source.url).hostname
        except ValueError:
            continue
        if host not in _OFFICIAL_HOSTS:
            continue
        # Require a matching identifier in the actual source title or excerpt,
        # not just an official-looking URL returned by the search engine.
        if _matches(source.title + " " + source.excerpt, patterns) and len(source.excerpt.strip()) >= 80:
            return None
    if _SQ.search(question):
        return ("Nuk arrita të siguroj një fragment të besueshëm nga burimi zyrtar "
                "që identifikon aktin e kërkuar. Për të shmangur një interpretim të gabuar, "
                "nuk mund të konfirmoj objektin e aktit, masat kombëtare të përafrimit "
                "ose boshllëqet ligjore pa burime. Provo kërkimin me një motor tjetër "
                "ose ngarko tekstin zyrtar të aktit. Lidhjet e hyrjes, nëse shfaqen, "
                "nuk përbëjnë verifikim të përmbajtjes.")
    return ("I could not obtain a reliable official excerpt identifying the requested act. "
            "I will not infer its subject, national measures or legal gaps without evidence. "
            "Try another search provider or supply the official text. Navigational links "
            "are not verification of the act's content.")
