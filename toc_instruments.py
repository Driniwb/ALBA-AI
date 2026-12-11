"""Detect clearly separate decisions inside an official EUR-Lex PDF.

A Council Decision establishing the EU position may include a separate
DRAFT decision for a joint association council. They have independent article
numbering and must never be merged or silently de-duplicated in a ToC.

This module splits the original PDF on *whole page boundaries only* and
preserves every original selected page. Ambiguous mid-page boundaries are
not inferred. No OCR, model calls, or legal-status verification occurs.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import re

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError


@dataclass(frozen=True)
class PdfInstrument:
    key: str
    label: str
    title: str
    first_page: int       # inclusive, 0-indexed
    final_page: int       # exclusive
    is_draft: bool = False


_ATTACHED_DRAFT = re.compile(
    r"(?is)^\s*DRAFT\s+DECISION\s+No\b"
)
_COUNCIL_DECISION = re.compile(
    r"(?i)\bCOUNCIL\s+DECISION\b"
)
_ENACTING_DECISION = re.compile(
    r"(?i)\bHAS\s+ADOPTED\s+THIS\s+DECISION\b"
)
_STABILISATION = re.compile(
    r"(?i)\bSTABILISATION\s+AND\s+ASSOCIATION\s+COUNCIL\b"
)


def identify_pdf_instruments(
    filename: str, data: bytes,
) -> tuple[PdfInstrument, ...]:
    """Identify high-confidence page-boundary Council Decision + draft annex.

    Return no options when detection is ambiguous; the regular ToC import
    then remains fail-closed on duplicate provisions. Only PDF data already
    screened as a public legal document can be used for this decision.
    """
    if not filename.lower().endswith(".pdf") or not data.startswith(b"%PDF-"):
        return ()
    # The normal upload screen has already limited page count and content;
    # avoid exposing user data or making network requests in this detection.
    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted or len(reader.pages) < 2 or len(reader.pages) > 180:
            return ()
        first_text = (reader.pages[0].extract_text() or "")
        if not (
            _COUNCIL_DECISION.search(first_text[:1800])
            and _ENACTING_DECISION.search(first_text)
        ):
            return ()
        possible = []
        for i in range(1, len(reader.pages)):
            header = (reader.pages[i].extract_text() or "")[:950]
            if _ATTACHED_DRAFT.search(header) and _STABILISATION.search(header):
                possible.append(i)
        if len(possible) != 1:
            return ()
        boundary = possible[0]
        citation_match = re.search(
            r"\((\d{4}/\d{1,5}/(?:EU|EC|EEC))\)", first_text,
            re.I,
        )
        citation = citation_match.group(1) if citation_match else ""
        main_text = "\n".join(
            (reader.pages[i].extract_text() or "") for i in range(boundary)
        )
        if not re.search(r"(?im)^\s*Article\s+1\s*$", main_text):
            return ()
        draft_text = (reader.pages[boundary].extract_text() or "")
        if not _ENACTING_DECISION.search(draft_text):
            return ()
        if not re.search(r"(?im)^\s*Article\s+1\s*$", draft_text):
            return ()
        return (
            PdfInstrument(
                key="council_decision",
                label=(
                    "Vendimi i Këshillit të BE-së"
                    + (f" {citation}" if citation else "")
                    + f" (faqet 1–{boundary})"
                ),
                title=(
                    "Council Decision"
                    + (f" {citation}" if citation else "")
                    + " — EU position on the EU–Albania Association Council"
                ),
                first_page=0, final_page=boundary,
            ),
            PdfInstrument(
                key="attached_draft",
                label=(
                    "Projektvendimi i Këshillit të Stabilizim-Asociimit "
                    f"(DRAFT; faqet {boundary + 1}–{len(reader.pages)})"
                ),
                title=(
                    "DRAFT — EU–Albania Stabilisation and Association Council "
                    "Decision (attached to Council Decision"
                    + (f" {citation}" if citation else "")
                    + "; not adopted by that decision)"
                ),
                first_page=boundary, final_page=len(reader.pages),
                is_draft=True,
            ),
        )
    except (PdfReadError, ValueError, KeyError, TypeError):
        return ()


def extract_pdf_instrument(
    filename: str, data: bytes, selected: PdfInstrument,
) -> bytes:
    """Return the unaltered selected source pages (not an invented new act)."""
    if selected not in identify_pdf_instruments(filename, data):
        raise ValueError("Instrument selection is not recognised for this PDF.")
    reader = PdfReader(BytesIO(data), strict=False)
    writer = PdfWriter()
    for page_number in range(selected.first_page, selected.final_page):
        writer.add_page(reader.pages[page_number])
    out = BytesIO()
    writer.write(out)
    return out.getvalue()
