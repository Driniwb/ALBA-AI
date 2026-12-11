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

from toc_builder import Provision, extract_document, pdf_extraction_flags
from toc_language import detect_toc_language
from toc_media import extract_source_media, group_pictures_by_unit, SourcePicture
from toc_template import built_in_blank_toc, create_toc_using_template
from toc_translation import translated_provisions
from toc_units import split_toc_units
from privacy_guard import BLOCK_NOTICE_SQ, screen_upload, scan_text_fields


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


def directive_title(filename: str, text: str) -> str:
    """Identify a source title without inventing a legal act reference."""
    head = text[:12000]
    match = re.search(
        r"(?i)\b(?:DIRECTIVE|DIREKTIV[AEË])\s+"
        r"(?:\((?:EU|BE|EC|KE)\)\s*)?"
        r"\d{4}/\d{1,5}/(?:EU|BE|EC|KE|EEC|KEE)\b",
        head,
    )
    if match:
        return match.group(0).strip()
    # Consolidated CELEX titles have many layouts. Keep the actual source
    # filename instead of inventing the directive's identifier.
    fallback = PurePath(filename).stem.replace("_", " ").strip()
    return fallback[:180] if fallback else "Direktiva e ngarkuar"


def prepare_toc(filename: str, data: bytes) -> PreparedToc:
    """Read and structure the ENTIRE public directive in a single operation."""
    checked = screen_upload(
        filename, data, public_legal=True, max_chars=240000,
    )
    if checked.blocked:
        raise ValueError(BLOCK_NOTICE_SQ)
    extracted = extract_document(filename, data)
    all_units = split_toc_units(extracted.text)
    # A Table of Concordance maps operative provisions, not the act's
    # preamble/recitals. Keep the extracted preamble available for audit,
    # but never include or translate it as a table row.
    preamble = (
        all_units[0].text
        if all_units and all_units[0].reference == "Introductory text / recitals"
        else ""
    )
    units = [u for u in all_units if u.reference != "Introductory text / recitals"]
    if not units or len({u.reference for u in units}) != len(units):
        raise ValueError("Referencat e dispozitave nuk janë identifikuar në mënyrë unike.")
    if not any(re.match(r"^(?:Neni\s+)?\d", u.reference) for u in units):
        raise ValueError("Nenet e direktivës nuk u identifikuan nga dokumenti.")
    if len(units) > 750:
        raise ValueError("Direktiva ka mbi 750 njësi; nuk mund të eksportohet e plotë.")
    language = detect_toc_language(units)
    if language not in {"sq", "en"}:
        raise ValueError(
            "Gjuha e dokumentit nuk u identifikua me siguri. "
            "Përdor një direktivë në shqip ose anglisht."
        )
    media = extract_source_media(filename, data, extracted.text)
    grouped, omitted = group_pictures_by_unit(
        extracted.text, units, media,
    )
    # Images within the intentionally excluded preamble are likewise omitted.
    # Any image outside both the preamble and operative units is an error,
    # rather than silently losing an operative figure.
    preamble_images = sum(
        picture.offset < len(preamble) for picture in media.pictures
    )
    if omitted != preamble_images:
        raise ValueError(
            "Disa figura nuk mund të lidhen me dispozitat e dokumentit. "
            "Rishiko formatin e burimit përpara eksportit."
        )
    title = directive_title(filename, extracted.text)
    if scan_text_fields(title, public_legal=True).blocked:
        raise ValueError(BLOCK_NOTICE_SQ)
    warnings = list(extracted.warnings) + list(media.warnings)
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
    )


def _english_reference(reference: str) -> str:
    """Use English labels for unnumbered article/annex references in Word."""
    article = re.fullmatch(r"Neni\\s+(\\d+[a-z]?)", reference, re.I)
    if article:
        return "Article " + article.group(1)
    annex = re.fullmatch(r"(?:ANEKSI|ANEKS)\\s+([IVXLCDM]+|\\d+)", reference, re.I)
    if annex:
        return "Annex " + annex.group(1)
    return reference


def export_word(
    prepared: PreparedToc, translations: dict[str, str] | None = None,
    *, output_language: str = "sq",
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
        units = translated_provisions(list(prepared.units), translations)
    else:
        units = list(prepared.units)

    images_by_reference = prepared.pictures
    if output_language == "en":
        original_to_english = {
            unit.reference: _english_reference(unit.reference)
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
        built_in_blank_toc(language=output_language), units, prepared.title,
        output_language=output_language,
        media_by_ref=images_by_reference,
        # Translated text offsets do not correspond to original source.
        text_positions_valid=(
            prepared.language == output_language
            and prepared.filename.lower().endswith(".docx")
        ),
    )
