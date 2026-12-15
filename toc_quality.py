"""Fail-closed structural and terminology checks for provisional ToC translations.

Automated QA detects known errors; it does NOT certify that a translation
is faithful or legally equivalent to the authentic EU provision.
"""
from __future__ import annotations

from collections import Counter
import re

_NON_LATIN = re.compile(
    "[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff"
    "\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
    "\u0400-\u052f\u0900-\u097f]"
)
_NUMBERS = re.compile(r"(?<!\w)\d+(?:[.,/]\d+)*(?!\w)")
_SOURCE_GLITCHES = (
    (re.compile(r"\bdirectiva\b", re.I), "Përdor 'Direktiva', jo 'directiva'."),
    (re.compile(r"\bprovizionet?\s+e\s+përgjithshme\b", re.I),
     "Përdor 'Dispozitat e përgjithshme'."),
    (re.compile(r"\bpa\s+dëmtojn[ëe]\b", re.I),
     "Përdor termin juridik 'pa cenuar' sipas kontekstit."),
    (re.compile(r"\bsanksione\s+të\s+frikësimshme\b", re.I),
     "Përdor 'sanksione dekurajuese' për dissuasive sanctions."),
    (re.compile(r"\bpunëtor[ëe]\s+sezon[ëe]\b", re.I),
     "Përdor 'punëtorë sezonalë'."),
    (re.compile(r"\bakuzin\s+schengen\b", re.I),
     "Përdor termin 'acquis i Schengenit' me rasën e duhur."),
    (re.compile(r"\bnuk\s+fal\s+të\s+drejta\b", re.I),
     "Përdor 'nuk jep të drejta'."),
    (re.compile(r"\bnuk\s+ka\s+përpunuar\s+detyrimin\b", re.I),
     "Përdor 'nuk ka përmbushur detyrimin'."),
    (re.compile(r"\bjanë\s+miratuar\s+këto\s+directiv[ëa]\b", re.I),
     "Formula përkatëse është 'KANË MIRATUAR KËTË DIREKTIVË'."),
)
_PUBLIC_ORDER = re.compile(r"\bpublic\s+order\b", re.I)
_PUBLIC_POLICY_BAD = re.compile(r"\bpolitik(?:ën|a|ës|ë)\s+publik(?:e|en|ës)\b", re.I)
_WITHOUT_PREJUDICE = re.compile(r"\bwithout\s+prejudice\b", re.I)
_BAD_PREJUDICE = re.compile(r"\bpa\s+(?:dëmtuar|dëmtojn[ëe])\b", re.I)


class TocQualityError(ValueError):
    """Safe, actionable category-only failure, without source text."""

    def __init__(self, issues: list[str], reference: str = ""):
        self.issues = tuple(issues)
        # Only bounded structural locators, never arbitrary model text.
        self.reference=reference if isinstance(reference,str) and len(reference)<=100 and re.fullmatch(
            r"(?:Act title|(?:(?:Neni|Article|Dispozitivi) )?\d+[a-z]?(?:\.(?:\d+|[a-zëç]{1,4}))*"
            r"|(?:ANNEX|ANEKSI|ANEKS|SHTOJCA) [A-Z0-9-]+(?:\.(?:\d+|[a-zëç]{1,4}))*"
            r"(?: / (?:Article|Neni) \d+[a-z]?(?:\.(?:\d+|[a-zëç]{1,4}))*)?)"
            r"(?: \[[spr]\d+\])?",reference,re.I) else ""
        label=(" ("+("Titulli i aktit" if self.reference=="Act title" else self.reference)+")") if self.reference else ""
        super().__init__(
            "Kontrolli i cilësisë nuk e lejoi eksportin" + label + ": "
            + "; ".join(issues[:6])
        )


def critical_translation_issues(
    source: str, translated: str, *, target_language: str = "sq"
) -> list[str]:
    """Identify high-confidence translation/structure faults requiring repair."""
    if target_language not in {"sq", "en"}:
        raise ValueError("Unsupported ToC output language.")
    issues: list[str] = []
    if not translated.strip():
        return ["Përkthimi është bosh."]
    if _NON_LATIN.search(translated):
        issues.append("U gjeneruan karaktere nga alfabete të papritura.")
    if Counter(_NUMBERS.findall(source)) != Counter(_NUMBERS.findall(translated)):
        issues.append("Numrat dhe referencat numerike nuk përputhen me burimin.")
    if len(translated.strip()) < max(1, len(source.strip()) * 0.22):
        issues.append("Teksti i përkthyer duket i ndërprerë ose i shkurtuar.")
    if translated.lstrip().startswith(("###", "Përkthimi:", "Translation:")):
        issues.append("Modeli ka kthyer shpjegim ose formatim, jo vetëm dispozitën.")
    if target_language == "sq":
        for pattern, advice in _SOURCE_GLITCHES:
            if pattern.search(translated):
                issues.append(advice)
        if _PUBLIC_ORDER.search(source) and _PUBLIC_POLICY_BAD.search(translated):
            issues.append("Për 'public order' përdor 'rendin publik'.")
        if _WITHOUT_PREJUDICE.search(source) and _BAD_PREJUDICE.search(translated):
            issues.append("Për 'without prejudice' përdor 'pa cenuar'.")
    return list(dict.fromkeys(issues))


def require_translation_quality(
    units: list, translations: dict[str, str], *, output_language: str
) -> None:
    """Block export on known serious translation errors, per legal unit."""
    for unit in units:
        candidate = translations.get(unit.reference, "")
        issues = critical_translation_issues(
            unit.text, candidate, target_language=output_language,
        )
        if issues:
            raise TocQualityError(issues, reference=unit.reference)
