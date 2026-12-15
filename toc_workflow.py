"""Single-upload EU Table of Concordance preparation and seven-column Word export.

All source processing is local. A Cloudflare call is made only by the caller
when the user explicitly requests translation of an English document.
National-law conformity is never inferred, and no source provision is omitted
silently when the document fits the published limits.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import PurePath
import re

from toc_builder import Provision, extract_document, pdf_extraction_flags, clean_eurlex_pdf_text, reflow_pdf_article_text
from toc_language import detect_toc_language
from toc_media import extract_source_media, group_pictures_by_unit, SourcePicture
from toc_template import built_in_blank_toc, create_toc_using_template
from toc_translation import translated_provisions
from toc_quality import require_translation_quality
from toc_parser import split_document_units
from toc_instruments import identify_pdf_instruments
from privacy_guard import BLOCK_NOTICE_SQ, screen_upload, scan_text_fields, upload_block_message

# Fixed public error explanations. Never echo extracted legal text, filenames,
# source fragments, internal paths, or parser exceptions to the browser.
_TOC_IMPORT_MESSAGES = {
    **{reason: upload_block_message(reason) for reason in (
        "personal_contact", "personal_identifier", "financial_identifier",
        "credentials", "confidential_classification", "filename", "sensitive_pattern",
    )},
    "pdf_read": (
        "PDF could not be read. Download the text-based PDF or DOCX of the "
        "individual legal act from EUR-Lex, then retry."
    ),
    "pdf_scanned": (
        "PDF has no selectable text (possibly scanned). Use a text-based "
        "EUR-Lex PDF or DOCX; scanned documents are not supported."
    ),
    "pdf_unreadable_pages": (
        "The PDF contains at least one page without readable text, "
        "possibly an image-only annex or a scanned page. ALBA will not "
        "silently omit those pages. Try an EUR-Lex DOCX or text-based PDF."
    ),
    "source_read": "The Word/PDF file could not be opened as a supported document.",
    "source_limit": (
        "The document exceeds ALBA's current page, file-size or text limits. "
        "Use the PDF/DOCX of the individual act, not an entire Official Journal issue."
    ),
    "article_not_found": (
        "The document was read, but no standalone Article headings were found. "
        "Check that you uploaded a directive with operative articles. "
        "An EUR-Lex PDF or DOCX with selectable text is recommended."
    ),
    "duplicate_references": (
        "The document was read, but article or paragraph references repeat "
        "and the ToC cannot safely map them. Check for duplicate headings, "
        "a table of contents or mixed acts in the PDF."
    ),
    "multiple_instruments": (
        "The PDF contains a Council Decision and a separate attached DRAFT "
        "decision with independent article numbering. Select one instrument "
        "in the ToC Builder before continuing. They cannot be merged safely."
    ),
    "language_uncertain": (
        "The text was extracted, but its language could not reliably be "
        "identified as English or Albanian. Use a single-language legal act."
    ),
    "unit_limit": (
        "The act contains more than 750 distinct ToC rows. A shorter "
        "single-act document is required."
    ),
    "structure": (
        "Article and paragraph boundaries could not be reconstructed "
        "reliably from this file. Try the text-based EUR-Lex DOCX or PDF."
    ),
    "media": (
        "The document contains images/figures that could not be associated "
        "reliably with their provisions. Try a DOCX or review the source."
    ),
}


class TocImportError(ValueError):
    """A safe, actionable import error with no uploaded legal text inside."""

    def __init__(self, code: str):
        if code not in _TOC_IMPORT_MESSAGES:
            raise ValueError("Unknown ToC import error code.")
        self.code = code
        super().__init__(_TOC_IMPORT_MESSAGES[code])


@dataclass(frozen=True)
class PreparedToc:
    source_id: str
    filename: str
    title: str
    language: str
    units: tuple[Provision, ...]
    pictures: dict[str, list[tuple[int, SourcePicture]]]
    warnings: tuple[str, ...]
    excluded_preamble: str = ""
    source_text_modified: bool = False


# Identity is extracted from the opening title, never from cited acts.
_ACT_HEADING = re.compile(
    r"(?m)^[ \t]*(?:(?:COMMISSION|COUNCIL|IMPLEMENTING|DELEGATED|"
    r"KOMISIONIT|KËSHILLIT|I|E|ZBATUESE|DELEGUAR)[ \t]+)*"
    r"(?P<kind>DIRECTIVE|REGULATION|DECISION|DIREKTIV[AEË]|"
    r"RREGULLORE|VENDIM)(?=[ \t\n(]|$)"
)
_TITLE_BOUNDARY = re.compile(
    r"(?im)^[ \t]*(?:Having regard\b|Whereas\b|Considering\b|"
    r"Duke pasur parasysh\b|Duke marrë parasysh\b|"
    r"\(\s*\d+\s*\)|Article\s+\d+\b|Neni\s+\d+\b)"
)
_ACT_NUMBER = re.compile(
    r"^\s*(?:\((?P<jur>EU|EC|EEC|BE|KE|KEE|EURATOM)\)\s*)?"
    r"(?:No\.?\s+|nr\.?\s+)?"
    r"(?P<a>\d{1,5})\s*/\s*(?P<b>\d{1,5})"
    r"(?:\s*/\s*(?P<suffix>EU|EC|EEC|BE|KE|KEE|EURATOM))?"
    r"(?![\w/])", re.I
)
_CELEX_FILENAME = re.compile(r"(?i)\bCELEX[_-]3(\d{4})([LRD])(\d{4,5})(?=[_.-]|$)")
# Only a standalone parenthesised identifier in the opening decision title
# is accepted for the older Official Journal decision layout.
_OLD_DECISION_NUMBER = re.compile(
    r"(?im)^[ \t]*\((\d{4}/\d{1,5}/(?:EU|EC|EEC|BE|KE|KEE))\)[ \t]*$"
)


def _source_act_title(filename: str, text: str) -> str | None:
    # The first heading must be within the opening title area, before any
    # recitals, legal bases or operative articles. Never scan further.
    head = text[:2500].replace("\u00a0", " ")
    boundary = _TITLE_BOUNDARY.search(head)
    if boundary:
        head = head[:boundary.start()]
    heading = _ACT_HEADING.search(head)
    if not heading:
        return None
    kind = heading.group("kind")
    tail = head[heading.end():]
    number = _ACT_NUMBER.match(tail)
    if number:
        identifier = " ".join(number.group(0).split())
        a, b = number.group("a"), number.group("b")
        # Historic regulations use No 123/2009; modern acts use 2009/123.
        if re.search(r"\b(?:No|nr)\.?\s", identifier, re.I) and len(b) == 4:
            year, serial = b, a
        else:
            year, serial = a, b
        if len(year) != 4:
            return None
    elif kind in {"DECISION", "VENDIM"}:
        old = _OLD_DECISION_NUMBER.search(tail)
        if not old:
            return None
        identifier = old.group(1)
        year, serial, _ = identifier.split("/")
    else:
        return None
    # An official filename is corroboration, never a source for inventing
    # the act's number. A mismatch means the identity is unconfirmed.
    file_ref = _CELEX_FILENAME.search(PurePath(filename).name)
    type_code = (
        "L" if kind.startswith(("DIRECT", "DIREKT")) else
        "R" if kind in {"REGULATION", "RREGULLORE"} else "D"
    )
    if file_ref and (
        file_ref.group(1) != year or file_ref.group(2).upper() != type_code
        or int(file_ref.group(3)) != int(serial)
    ):
        return None
    prefix = " ".join(head[heading.start():heading.end()].split())
    return f"{prefix} {identifier}"


def directive_title(filename: str, text: str) -> str:
    """Use verified opening title or the literal filename, not a cited act."""
    title = _source_act_title(filename, text)
    if title:
        return title
    fallback = PurePath(filename).stem.replace("_", " ").strip()
    return fallback[:180] if fallback else "Dokumenti i ngarkuar"


def prepare_toc(filename: str, data: bytes) -> PreparedToc:
    """Read and structure the ENTIRE public directive in a single operation."""
    checked = screen_upload(
        filename, data, public_legal=True, max_chars=240000,
    )
    if checked.blocked:
        if checked.reason in {"too_much_text", "file_size"}:
            raise TocImportError("source_limit")
        if checked.reason == "uninspectable_file":
            if filename.lower().endswith(".pdf"):
                # Diagnose unreadable pages without returning or disclosing
                # any text from rejected material to the user or AI model.
                try:
                    from io import BytesIO
                    from pypdf import PdfReader
                    reader = PdfReader(BytesIO(data), strict=False)
                    if reader.is_encrypted:
                        raise TocImportError("pdf_read")
                    readable = [
                        bool((page.extract_text() or "").strip())
                        for page in reader.pages
                    ]
                    if readable and not any(readable):
                        raise TocImportError("pdf_scanned")
                    if readable and not all(readable):
                        raise TocImportError("pdf_unreadable_pages")
                except TocImportError:
                    raise
                except Exception:
                    pass
                raise TocImportError("pdf_read")
            raise TocImportError("source_read")
        raise TocImportError(checked.reason if checked.reason in _TOC_IMPORT_MESSAGES else "sensitive_pattern")
    try:
        extracted = extract_document(filename, data)
    except ValueError as exc:
        reason = str(exc)
        if "No extractable text" in reason:
            raise TocImportError("pdf_scanned") from exc
        if any(term in reason for term in (
            "240,000-character", "180-page", "12 MB",
        )):
            raise TocImportError("source_limit") from exc
        raise TocImportError(
            "pdf_read" if filename.lower().endswith(".pdf") else "source_read"
        ) from exc
    # A Council Decision may attach an entirely separate, not-yet-adopted
    # draft decision. Their Article 1 / Article 2 headings are legitimately
    # repeated; a ToC must first select one instrument, never merge them.
    if filename.lower().endswith(".pdf") and identify_pdf_instruments(
        filename, data
    ):
        raise TocImportError("multiple_instruments")
    try:
        all_units = split_document_units(extracted.text, filename=filename, data=data)
    except (AssertionError, ValueError) as exc:
        if "more than 750" in str(exc):
            raise TocImportError("unit_limit") from exc
        raise TocImportError("structure") from exc
    # A Table of Concordance maps operative provisions, not the act's
    # preamble/recitals. Keep the extracted preamble available for audit,
    # but never include or translate it as a table row.
    preamble = (
        all_units[0].text
        if all_units and all_units[0].reference == "Introductory text / recitals"
        else ""
    )
    units = [u for u in all_units if u.reference != "Introductory text / recitals"]
    if not units or not any(
        re.match(r"^(?:Neni\s+)?\d", u.reference) for u in units
    ):
        raise TocImportError("article_not_found")
    if len({u.reference for u in units}) != len(units):
        raise TocImportError("duplicate_references")
    if len(units) > 750:
        raise TocImportError("unit_limit")
    language = detect_toc_language(units)
    if language not in {"sq", "en"}:
        raise TocImportError("language_uncertain")
    try:
        media = extract_source_media(filename, data, extracted.text)
        grouped, omitted = group_pictures_by_unit(
            extracted.text, units, media,
        )
    except (AssertionError, ValueError) as exc:
        raise TocImportError("media") from exc
    # Images within the intentionally excluded preamble are likewise omitted.
    # Any image outside both the preamble and operative units is an error,
    # rather than silently losing an operative figure.
    preamble_images = sum(
        picture.offset < len(preamble) for picture in media.pictures
    )
    if omitted != preamble_images:
        raise TocImportError("media")
    # Associate figures against the ORIGINAL text before removing recognisable
    # publisher headers/footers; this preserves the source mapping.
    removed_layout_count = 0
    reflowed_count = 0
    if filename.lower().endswith(".pdf"):
        clean_units = []
        for unit in units:
            cleaned, removed = clean_eurlex_pdf_text(unit.text)
            removed_layout_count += len(removed)
            if not cleaned.strip():
                raise TocImportError("structure")
            # Only ordinary article prose is reflowed. Annexes, embedded
            # figures and technical layouts keep their original line order.
            if (
                re.match(r"^(?:Neni\s+)?\d", unit.reference)
                and not grouped.get(unit.reference)
            ):
                reflowed = reflow_pdf_article_text(cleaned)
                reflowed_count += int(reflowed != cleaned)
                cleaned = reflowed
            clean_units.append(Provision(unit.reference, cleaned))
        units = clean_units
    title = directive_title(filename, extracted.text)
    if scan_text_fields(title, public_legal=True).blocked:
        raise ValueError(BLOCK_NOTICE_SQ)
    warnings = list(extracted.warnings) + list(media.warnings)
    if _source_act_title(filename, extracted.text) is None:
        warnings.insert(0, "Identiteti i aktit nuk u konfirmua nga titulli burimor; "
                        "shfaqet vetëm emri i skedarit. Verifikojeni me dokumentin origjinal.")
    if removed_layout_count:
        warnings.append(
            f"{removed_layout_count} rreshta të identifikuar si tituj ose "
            "shënime botimi EUR-Lex janë përjashtuar nga rreshtat e ToC."
        )
    if reflowed_count:
        warnings.append(
            f"Në {reflowed_count} njësi janë bashkuar rreshtat vizualë të "
            "PDF-së; titujt dhe kufijtë e identifikueshëm të paragrafëve ruhen."
        )
    if filename.lower().endswith(".pdf"):
        warnings.append(
            "Referencat dhe shënimet fundore jo të identifikuara si elemente "
            "botimi ruhen; kontrolloni vendosjen e tyre ndaj burimit."
        )
    if preamble:
        warnings.append(
            "Preambula dhe konsideratat hyrëse janë përjashtuar nga "
            "rreshtat e Tabelës së Përputhshmërisë."
        )
    if preamble_images:
        warnings.append(
            f"{preamble_images} figurë/a të pjesës hyrëse nuk përfshihen në tabelë."
        )
    if pdf_extraction_flags(extracted.text):
        warnings.append("PDF-ja mund të përmbajë shënime faqesh ose ndarje fjalësh.")
    if checked.warning:
        warnings.append(checked.warning)
    return PreparedToc(
        source_id=hashlib.sha256(filename.encode("utf-8") + b"\0" + data).hexdigest()[:24],
        filename=filename,
        title=title,
        language=language,
        units=tuple(units),
        pictures=grouped,
        warnings=tuple(dict.fromkeys(warnings)),
        excluded_preamble=preamble,
        source_text_modified=bool(removed_layout_count or reflowed_count),
    )


def localised_reference(reference,language):
    """Translate only structural labels, never legal numbering."""
    if language not in {"sq","en"}:
        raise ValueError("Unsupported output language")
    reference=re.sub(r"(?i)^(?:Neni|Article)\s+(?=\d)",
                     "Article " if language=="en" else "Neni ",reference)
    def annex_label(match):
        original=match.group(0).strip()
        if language=="en":
            return (original if original.casefold()=="annex" else "Annex")+" "
        return (original if original.casefold() in {"aneksi","aneks","shtojca"} else "ANEKSI")+" "
    reference=re.sub(r"(?i)^(?:Annex|Aneksi|Aneks|Shtojca)\s+(?=[IVXLCDM0-9A-Z])",
                     annex_label,reference)
    reference=re.sub(r"(?i)( / )(?:Article|Neni)\s+(?=\d)",
                     r"\1"+("Article " if language=="en" else "Neni "),reference)
    return reference

def _english_reference(reference):
    return localised_reference(reference,"en")


def export_word(
    prepared: PreparedToc, translations: dict[str, str] | None = None,
    *, output_language: str = "sq", display_title=None,
) -> bytes:
    """Generate a seven-column ToC in Albanian or English.

    The output language controls both the Word headings and the EU text.
    When the source is in the same language, no model translation is needed.
    """
    if output_language not in {"sq", "en"}:
        raise ValueError("Gjuha e tabelës duhet të jetë shqip ose anglisht.")
    if prepared.language != output_language:
        if translations is None:
            raise ValueError("Përkthimi për gjuhën e zgjedhur nuk është përfunduar.")
        require_translation_quality(
            list(prepared.units), translations,
            output_language=output_language,
        )
        units = translated_provisions(list(prepared.units), translations)
    else:
        units = list(prepared.units)

    images_by_reference = prepared.pictures
    if output_language in {"en","sq"}:
        original_to_english = {
            unit.reference: localised_reference(unit.reference,output_language)
            for unit in units
        }
        if len(set(original_to_english.values())) != len(units):
            raise ValueError("English provision references are not unique.")
        units = [
            Provision(original_to_english[unit.reference], unit.text)
            for unit in units
        ]
        images_by_reference = {
            original_to_english.get(ref, ref): value
            for ref, value in prepared.pictures.items()
        }
    return create_toc_using_template(
        built_in_blank_toc(language=output_language), units, display_title or prepared.title,
        output_language=output_language,
        media_by_ref=images_by_reference,
        # Translated text offsets do not correspond to original source.
        text_positions_valid=(
            prepared.language == output_language
            and not prepared.source_text_modified
            and prepared.filename.lower().endswith(".docx")
        ),
    )
