"""Local, fail-closed preflight for public/synthetic ALBA inputs.

No external model, logging, cache or analytics calls. A private file *is*
temporarily read in Streamlit server memory to screen it; no detector can
classify unseen bytes. Never print, return or log matched sensitive values.
The regexes are deliberately heuristic: false positives and missed sensitive
information remain possible. This is not a privacy guarantee or DLP product.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile
import re
import xml.etree.ElementTree as ET

MAX_UPLOAD_BYTES = 4 * 1024 * 1024
MAX_PUBLIC_LEGAL_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 18 * 1024 * 1024
MAX_PDF_PAGES = 35
MAX_PUBLIC_LEGAL_PDF_PAGES = 180
MAX_ATTACHMENT_TEXT = 10000
SUPPORTED = {".txt", ".md", ".docx", ".xlsx", ".pdf", ".pptx"}

BLOCK_NOTICE = (
    "ALBA blocked processing because the material may contain personal, "
    "sensitive or confidential information, or cannot be screened reliably. "
    "No request has been sent to the AI model. Remove identifying information "
    "or use a public/synthetic document."
)
BLOCK_NOTICE_SQ = (
    "ALBA e bllokoi përpunimin: materiali mund të përmbajë të dhëna "
    "personale, sensitive ose konfidenciale, ose nuk kontrollohet me "
    "besueshmëri. Nuk është dërguar kërkesë te modeli AI. "
    "Hiqni identifikuesit ose përdorni material publik/sintetik."
)

# Patterns are only for screening. Matches are *never* surfaced to the UI.
EMAIL = re.compile(r"(?<![\w.+-])[\w.+%-]+@(?:[a-zA-Z0-9-]+\.)+[A-Za-z]{2,}(?!\w)")
AL_NID = re.compile(r"(?<![A-Z0-9])[A-Z]\d{8}[A-Z](?![A-Z0-9])")
IBAN = re.compile(r"(?<!\w)[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]){11,30}(?!\w)")
PERSONAL_PHONE = re.compile(
    r"(?<![\d])(?:\+355|00355)\s*6[789](?:[\s.-]?\d){7}(?!\d)"
    r"|(?<!\d)06[789](?:[\s.-]?\d){7}(?!\d)"
    r"|(?:\b(?:tel(?:ephone)?|telefon|celular|mobile|cel|phone)\s*[:\-]\s*)"
    r"(?:\+?\d[\s.()\-]?){7,16}",
    re.IGNORECASE,
)
LABELED_ID = re.compile(
    r"\b(?:passport(?:\s+number)?|pasaport(?:ë|a)?|national\s+id|"
    r"personal\s+id|ssn|social\s+security\s+number|"
    r"numri\s+personal|numër\s+identifikimi|nid|"
    r"emri\s+dhe\s+mbiemri|full\s+name|"
    r"mbiemri|emri\s*i\s*personit)"
    r"\s*[:=#-]\s*\S{2,}",
    re.IGNORECASE,
)
LABELED_PERSON = re.compile(
    r"(?im)^\s*(?:full\s+name|first\s+and\s+last\s+name|"
    r"name|surname|last\s+name|emri|mbiemri|"
    r"emri\s+dhe\s+mbiemri|datëlindja|date\s+of\s+birth)"
    r"\s*[:=#-]\s*\S{2,}",
    re.IGNORECASE,
)
PERSONAL_FINANCE = re.compile(
    r"\b(?:my\s+(?:salary|bank\s+account)|"
    r"paga\s+ime|llogaria\s+ime\s+bankare|"
    r"account\s+number|bank\s+account\s+number|"
    r"numri\s+i\s+llogarisë\s+bankare)"
    r"\s*[:#-]?\s*[\w\d€$]{3,}",
    re.IGNORECASE,
)
CREDENTIALS = re.compile(
    r"\b(?:api[_ -]?key|secret[_ -]?key|password|fjalëkalim|"
    r"authorization|bearer\s+token|access[_ -]?token|private[_ -]?key)"
    r"\s*[:=]\s*\S{6,}",
    re.IGNORECASE,
)
PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    re.IGNORECASE,
)
CONFIDENTIAL = re.compile(
    r"\b(?:strictly confidential|confidential|internal only|"
    r"for internal use only|non-public|secret document|"
    r"konfidencial(?:e)?|sekret\s+(?:shtetëror|profesional)|"
    r"vetëm\s+për\s+përdorim\s+të\s+brendshëm|"
    r"dokument\s+i\s+brendshëm)\b",
    re.IGNORECASE,
)
# Public acts discuss confidentiality, health, and privacy as legal concepts.
# Treat such vocabulary as non-sensitive ONLY in the public-law workflow.
# Explicit classification markers and filled patient fields remain forbidden.
CLASSIFICATION_LABEL = re.compile(
    r"(?im)^\s*(?:(?:strictly\s+confidential|for\s+internal\s+use\s+only|"
    r"vetëm\s+për\s+përdorim\s+të\s+brendshëm|"
    r"konfidenciale?\s*(?:[-–]\s*(?:draft|projekt|i\s+brendshëm))?|"
    r"confidential\s+(?:draft|document|report|memo|note))\s*"
    r"|(?:classification|klasifikimi)\s*[:=-]\s*"
    r"(?:confidential|konfidencial|secret|sekret))\s*$",
    re.IGNORECASE,
)
PRIVATE_CASE_LABEL = re.compile(
    r"(?im)^\s*(?:patient\s+(?:record|name)|medical\s+record|"
    r"kartelë\s+mjekësore|diagnoz[ëa]|date\s+of\s+birth|datëlindja)"
    r"\s*[:=]\s*\S+",
    re.IGNORECASE,
)

SENSITIVE_HEALTH = re.compile(
    r"\b(?:medical\s+records?|patient\s+record|diagnos(?:is|ed)|"
    r"raport\s+mjekësor|kartelë\s+mjekësore|"
    r"historik\s+shëndetësor|diagnoz(?:ë|a|uar)|"
    r"rezultat(?:et)?\s+e\s+analizave\s+mjekësore)\b",
    re.IGNORECASE,
)
LABELED_ADDRESS = re.compile(
    r"\b(?:home\s+address|residential\s+address|"
    r"adresa\s+e\s+banimit|adresa\s+personale)"
    r"\s*[:#-]\s*\S{3,}",
    re.IGNORECASE,
)
CARD_CANDIDATE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


@dataclass(frozen=True)
class ScanResult:
    blocked: bool
    reason: str = ""

    @property
    def notice(self) -> str:
        return BLOCK_NOTICE_SQ


@dataclass(frozen=True)
class AttachmentResult:
    blocked: bool
    text: str = ""
    reason: str = ""
    warning: str = ""


def _valid_card(number: str) -> bool:
    digits = re.sub(r"\D", "", number)
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d)
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


# Public legal texts often include unfilled model forms and official contact
# points. These exceptions apply only to screening, never to source/export text.
_PUBLIC_ROLE_EMAIL = re.compile(
    r"(?i)^(?:info|kontakt|contact|enquiries|inquiries|helpdesk|support|"
    r"secretariat|sekretaria|zyra|office|registry|protokolli|"
    r"communications|press|media|dpo|edpb|eur-lex)"
    r"(?:[._-][a-z]{2,20})?@"
    r"(?:[a-z0-9-]+\.)*(?:gov\.al|europa\.eu)$"
)
_FORM_PLACEHOLDER = re.compile(
    r"(?im)(?:[:=#-])[ \t]*(?:[._…–—-]{2,}|"
    r"\[(?:name|surname|emri|mbiemri|insert|plotëso|date|data|"
    r"number|numri|address|adresa|signature|nënshkrimi)\]|"
    r"<(?:name|surname|date|number|address)>|[xX]{3,})"
    r"[ \t]*(?=$|[;\n])"
)
# An IBAN-like string in a law may instead be a language/page identifier.
# Require a valid checksum OR an explicitly labelled plausible bank number.
# General document screening keeps its original conservative regex.
_LEGAL_IBAN = re.compile(
    r"(?<!\w)[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]){11,30}(?!\w)"
)
_EXPLICIT_IBAN = re.compile(
    r"\bIBAN[ \t]*[:=]?[ \t]+[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]){11,30}(?!\w)",
    re.I
)


# Fixed lengths for common European IBAN countries, plus Albania and
# neighbouring banking jurisdictions. Explicitly labelled IBANs are
# independently screened even if a country is absent here.
_IBAN_LENGTHS = dict(
    AL=28, AD=24, AT=20, BE=16, BA=20, BG=22, CH=21, CY=28,
    CZ=24, DE=22, DK=18, EE=20, ES=24, FI=18, FR=27, GB=22,
    GE=22, GI=23, GR=27, HR=21, HU=28, IE=22, IS=26, IT=27,
    LI=21, LT=20, LU=20, LV=21, MC=27, MD=24, ME=22, MK=19,
    MT=31, NL=18, NO=15, PL=28, PT=25, RO=24, RS=22, SE=24,
    SI=19, SK=24, SM=27, TR=26, UA=29, VA=22, XK=20,
    AE=23, BH=22, BR=29, CR=22, DO=28, EG=29, IL=23, IQ=23,
    JO=30, KW=30, KZ=20, LB=28, MA=28, MU=30, PK=24, QA=29,
    SA=24, TN=24, TL=23, VG=24,
)


def _valid_iban_candidate(value: str) -> bool:
    compact = re.sub(r"[^A-Z0-9]", "", value.upper())
    size = _IBAN_LENGTHS.get(compact[:2], 0)
    if not size or len(compact) < size:
        return False
    iban = compact[:size]
    rotated = iban[4:] + iban[:4]
    digits = "".join(str(ord(ch)-55) if ch.isalpha() else ch
                     for ch in rotated)
    return int(digits) % 97 == 1


def _public_legal_scan(text: str) -> ScanResult:
    # Exempt only exact empty form placeholders and role-based official
    # mailboxes. Named/personal email addresses remain blocked.
    # Preserve all original source text for translation and Word output.
    if any(not _PUBLIC_ROLE_EMAIL.fullmatch(m.group())
           for m in EMAIL.finditer(text)):
        return ScanResult(True, "personal_contact")
    # Remove just the empty field's separator from the screening copy so a
    # following label is not interpreted as a value on the next line.
    screened = _FORM_PLACEHOLDER.sub("", text)
    if CLASSIFICATION_LABEL.search(text):
        return ScanResult(True, "confidential_classification")
    if CREDENTIALS.search(text) or PRIVATE_KEY_BLOCK.search(text):
        return ScanResult(True, "credentials")
    if (
        _EXPLICIT_IBAN.search(text)
        or any(_valid_iban_candidate(m.group())
               for m in _LEGAL_IBAN.finditer(text))
        or any(_valid_card(m.group()) for m in CARD_CANDIDATE.finditer(text))
    ):
        return ScanResult(True, "financial_identifier")
    if (
        AL_NID.search(text.upper()) or PERSONAL_PHONE.search(text)
        or PERSONAL_FINANCE.search(text)
        or any(pattern.search(screened) for pattern in (
            LABELED_ID, LABELED_PERSON, LABELED_ADDRESS, PRIVATE_CASE_LABEL,
        ))
    ):
        return ScanResult(True, "personal_identifier")
    return ScanResult(False)


def scan_text(text: str, *, public_legal: bool = False) -> ScanResult:
    """Screen without exposing matches; allow normative vocabulary in public acts.

    Public-law mode is only for declared, published legislation. It relaxes
    *topic words*, not credential, personal-identifier or classification checks.
    """
    if not isinstance(text, str):
        return ScanResult(True, "uninspectable_text")
    if not text:
        return ScanResult(False)
    if public_legal:
        return _public_legal_scan(text)
    hard_patterns = (
        EMAIL, AL_NID, IBAN, PERSONAL_PHONE, LABELED_ID,
        LABELED_PERSON, PERSONAL_FINANCE, CREDENTIALS,
        PRIVATE_KEY_BLOCK, LABELED_ADDRESS,
    )
    if (
        any(pattern.search(text.upper() if pattern in (AL_NID, IBAN) else text)
            for pattern in hard_patterns)
        or CLASSIFICATION_LABEL.search(text)
    ):
        return ScanResult(True, "sensitive_pattern")
    if public_legal:
        if PRIVATE_CASE_LABEL.search(text):
            return ScanResult(True, "sensitive_pattern")
    elif CONFIDENTIAL.search(text) or SENSITIVE_HEALTH.search(text):
        return ScanResult(True, "sensitive_pattern")
    if any(_valid_card(m.group()) for m in CARD_CANDIDATE.finditer(text)):
        return ScanResult(True, "financial_identifier")
    return ScanResult(False)


def scan_text_fields(*fields: str, public_legal: bool = False) -> ScanResult:
    for field in fields:
        result = scan_text(field, public_legal=public_legal)
        if result.blocked:
            return result
    return ScanResult(False)


def _pdf_has_images(page) -> bool:
    """Reject image-only or mixed image pages: no OCR or visual PII detection."""
    try:
        resources = page.get("/Resources")
        if not resources:
            return False
        xobjs = resources.get_object().get("/XObject")
        if not xobjs:
            return False
        for obj in xobjs.get_object().values():
            ref = obj.get_object()
            if ref.get("/Subtype") == "/Image":
                return True
    except Exception:
        # Unknown/unsupported layout means the file cannot be screened.
        return True
    return False


def _is_genuinely_blank_pdf_page(page) -> bool:
    """Recognise blank pages without accepting image-only or vector-only pages.

    Only layout/state operators are allowed. Drawing, image and text-painting
    operations require visible text screening or rejection. When in doubt,
    this check fails closed rather than losing source material silently.
    """
    if _pdf_has_images(page):
        return False
    try:
        from pypdf.generic import ContentStream
        contents = page.get_contents()
        if contents is None:
            return True
        ops = ContentStream(contents, page.pdf).operations
        formatting_only = {
            b"q", b"Q", b"cm", b"BT", b"ET", b"Tf", b"TL",
            b"Tm", b"Td", b"TD", b"Tc", b"Tw", b"Tz", b"Tr",
            b"Ts", b"rg", b"RG", b"g", b"G", b"k", b"K",
            b"w", b"J", b"j", b"M", b"d", b"i",
        }
        return all(operator in formatting_only for _, operator in ops)
    except Exception:
        return False


def _read_pdf(data: bytes, *, public_legal: bool = False) -> tuple[str, bool]:
    """Extract PDF text only. Graphics never reach the AI model.

    A public legal PDF may contain a logo, stamp or diagram. Its readable
    text is still extractable; clearly warn that images/figures are omitted.
    Image-only and unreadable-content pages remain rejected. Genuinely\n    blank spacer pages may be skipped only for public legal material.
    """
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data), strict=False)
    if reader.is_encrypted:
        raise ValueError("encrypted")
    max_pages = MAX_PUBLIC_LEGAL_PDF_PAGES if public_legal else MAX_PDF_PAGES
    if not reader.pages or len(reader.pages) > max_pages:
        raise ValueError("invalid_page_count")
    text_parts = []
    has_images = False
    for page in reader.pages:
        contains_images = _pdf_has_images(page)
        if contains_images and not public_legal:
            raise ValueError("images_not_inspectable")
        text = page.extract_text() or ""
        if not text.strip():
            # Some official legal PDFs contain genuinely empty spacer pages.
            # Such pages have no text to screen and no graphics to preserve.
            # A page containing unreadable images or vector content remains
            # rejected, since it might contain legal text or personal data.
            if public_legal and _is_genuinely_blank_pdf_page(page):
                continue
            raise ValueError("textless_page")
        text_parts.append(text)
        has_images = has_images or contains_images
    if not text_parts:
        raise ValueError("all_pages_blank")
    return "\n\n".join(text_parts), has_images


def _read_docx(data: bytes, *, public_legal: bool = False) -> tuple[str, bool]:
    with ZipFile(BytesIO(data)) as archive:
        members = archive.infolist()
        names = {m.filename for m in members}
        if "word/document.xml" not in names or len(members) > 1500:
            raise ValueError("invalid_docx")
        if sum(m.file_size for m in members) > MAX_UNCOMPRESSED_BYTES:
            raise ValueError("uncompressed_limit")
        contains_media = False
        for m in members:
            if (
                m.file_size > MAX_UNCOMPRESSED_BYTES
                or (m.compress_size and m.file_size > 150 * m.compress_size
                    and m.file_size > 100_000)
            ):
                raise ValueError("decompression_risk")
            lower = m.filename.lower()
            if lower.startswith("word/media/"):
                if not public_legal or not lower.endswith(
                    (".png", ".jpg", ".jpeg", ".gif", ".bmp",
                     ".tif", ".tiff", ".emf", ".wmf")
                ):
                    raise ValueError("embedded_media_or_code")
                contains_media = True
            if (
                lower.startswith(("word/embeddings/", "word/activex/"))
                or lower.endswith((".bin", ".exe", ".js", ".vbs"))
            ):
                raise ValueError("embedded_media_or_code")
        collected = []
        # Collect visible text *and* notes, headers, hidden tracked revisions,
        # and document-prop strings for screening; never include markup/bytes.
        for path in sorted(names):
            if not path.endswith(".xml"):
                continue
            if not (
                path.startswith(("word/", "docProps/", "customXml/"))
            ):
                continue
            root = ET.fromstring(archive.read(path))
            for item in root.iter():
                tag = item.tag.rsplit("}", 1)[-1]
                if tag in {"t", "delText", "instrText", "creator", "lastModifiedBy",
                           "description", "subject", "title", "keywords"} and item.text:
                    collected.append(item.text)
        result = "\n".join(collected)
        if not result.strip():
            raise ValueError("no_text")
        return result, contains_media


def _read_office_package(
    data: bytes, extension: str, *, public_legal: bool = False
) -> tuple[str, bool]:
    """Read text-only XLSX/PPTX without interpreting formulas or embedded media.

    Inspect all worksheets (including hidden sheets), slides and speaker notes.
    Reject macros, embedded payloads, unsafe archive sizes and malformed XML.
    """
    expected = (
        "xl/workbook.xml" if extension == ".xlsx"
        else "ppt/presentation.xml"
    )
    parts = []
    with ZipFile(BytesIO(data)) as archive:
        members = archive.infolist()
        names = {member.filename for member in members}
        if (len(members) > 1500 or expected not in names
                or "[Content_Types].xml" not in names):
            raise ValueError("invalid_office_package")
        if sum(m.file_size for m in members) > MAX_UNCOMPRESSED_BYTES:
            raise ValueError("uncompressed_limit")

        has_media = False
        for member in members:
            path = member.filename.lower()
            if (member.file_size > MAX_UNCOMPRESSED_BYTES
                    or (member.compress_size
                        and member.file_size > 150 * member.compress_size
                        and member.file_size > 100_000)
                    or path.startswith("/")
                    or ".." in member.filename.split("/")
                    or "\\" in member.filename):
                raise ValueError("unsafe_office_archive")
            if (
                "/embeddings/" in path or "/activex/" in path
                or "/externallinks/" in path or "vbaproject" in path
                or path.endswith((".bin", ".exe", ".js", ".vbs", ".xlsm", ".pptm"))
            ):
                raise ValueError("embedded_media_or_code")
            if "/media/" in path:
                if (not public_legal or not path.endswith((
                    ".png", ".jpg", ".jpeg", ".gif", ".bmp",
                    ".tif", ".tiff", ".emf", ".wmf", ".svg",
                ))):
                    raise ValueError("embedded_media_or_code")
                has_media = True
            if "/charts/" in path:
                has_media = True

        if extension == ".xlsx":
            shared = []
            if "xl/sharedStrings.xml" in names:
                root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                for item in root.iter():
                    if item.tag.rsplit("}", 1)[-1] == "si":
                        shared.append("".join(
                            child.text or "" for child in item.iter()
                            if child.tag.rsplit("}", 1)[-1] == "t"
                        ))
            worksheets = sorted(
                name for name in names
                if name.startswith("xl/worksheets/")
                and name.endswith(".xml") and "/_rels/" not in name
            )
            if not worksheets:
                raise ValueError("no_worksheets")
            for sheet in worksheets:
                root = ET.fromstring(archive.read(sheet))
                for cell in root.iter():
                    if cell.tag.rsplit("}", 1)[-1] != "c":
                        continue
                    kind = cell.get("t", "")
                    ref = cell.get("r", "")
                    values = []
                    for node in cell.iter():
                        tag = node.tag.rsplit("}", 1)[-1]
                        if tag == "f" and node.text:
                            values.append("Formula: " + node.text)
                        elif tag == "v" and node.text:
                            value = node.text
                            if kind == "s":
                                position = int(value)
                                if position < 0 or position >= len(shared):
                                    raise ValueError("invalid_shared_string")
                                value = shared[position]
                            values.append(value)
                        elif tag == "t" and node.text and kind == "inlineStr":
                            values.append(node.text)
                    if values:
                        parts.append(sheet + " " + ref + ": " + " ".join(values))
        else:
            slides = sorted(
                name for name in names
                if (name.startswith("ppt/slides/slide")
                    or name.startswith("ppt/notesSlides/notesSlide"))
                and name.endswith(".xml") and "/_rels/" not in name
            )
            if not slides or not any(name.startswith("ppt/slides/") for name in slides):
                raise ValueError("no_slides")
            for slide in slides:
                root = ET.fromstring(archive.read(slide))
                text_runs = [
                    item.text for item in root.iter()
                    if item.tag.rsplit("}", 1)[-1] == "t" and item.text
                ]
                if text_runs:
                    parts.append(slide + ": " + " ".join(text_runs))

        # Include chart labels and notes/comments where these are text.
        for name in sorted(names):
            if not name.endswith(".xml"):
                continue
            if extension == ".xlsx":
                auxiliary = name.startswith((
                    "xl/comments", "xl/threadedComments/", "xl/charts/"
                ))
            else:
                auxiliary = name.startswith((
                    "ppt/charts/", "ppt/comments/", "ppt/commentAuthors"
                ))
            if not auxiliary:
                continue
            root = ET.fromstring(archive.read(name))
            fragments = [
                node.text for node in root.iter()
                if node.tag.rsplit("}", 1)[-1] in {"t", "v", "text"}
                and node.text
            ]
            if fragments:
                parts.append(name + ": " + " ".join(fragments))
    text = "\n".join(parts)
    if not text.strip():
        raise ValueError("no_text")
    return text, has_media


def screen_upload(
    filename: str,
    data: bytes,
    *,
    max_chars: int = MAX_ATTACHMENT_TEXT,
    public_legal: bool = False,
) -> AttachmentResult:
    """Screen uploaded text, with a dedicated public normative-act workflow.

    Public-law mode requires explicit user declaration in the calling UI.
    Every byte stays in Streamlit's upload processing; only extracted and
    screened TEXT can be submitted to the model, never embedded images.
    """
    if not isinstance(filename, str) or not isinstance(data, bytes):
        return AttachmentResult(True, reason="invalid_upload")
    upload_limit = (
        MAX_PUBLIC_LEGAL_UPLOAD_BYTES if public_legal else MAX_UPLOAD_BYTES
    )
    if not data or len(data) > upload_limit:
        return AttachmentResult(True, reason="file_size")
    extension = PurePath(filename).suffix.lower()
    if extension not in SUPPORTED:
        return AttachmentResult(True, reason="unsupported_extension")
    if scan_text(filename, public_legal=public_legal).blocked:
        return AttachmentResult(True, reason="filename")
    warning = ""
    try:
        if extension in {".txt", ".md"}:
            if b"\x00" in data:
                raise ValueError("binary")
            text = data.decode("utf-8-sig")
        elif extension == ".pdf":
            if not data.startswith(b"%PDF-"):
                raise ValueError("invalid_pdf")
            text, has_images = _read_pdf(data, public_legal=public_legal)
            if has_images:
                warning = (
                    "PDF has images or graphics that ALBA did not read. "
                    "Only extracted text will be used; verify figures and annexes."
                )
        elif extension in {".xlsx", ".pptx"}:
            if not data.startswith(b"PK"):
                raise ValueError("invalid_office_package")
            text, has_media = _read_office_package(
                data, extension, public_legal=public_legal,
            )
            if has_media:
                warning = (
                    "Only extracted text and cell values are available. "
                    "Embedded images and visual charts were not interpreted."
                )
        else:
            if not data.startswith(b"PK"):
                raise ValueError("invalid_docx")
            text, has_media = _read_docx(data, public_legal=public_legal)
            if has_media:
                warning = (
                    "DOCX has images that ALBA did not read. "
                    "Only extracted text will be used; verify any diagram or annex."
                )
        if len(text) > max_chars:
            return AttachmentResult(True, reason="too_much_text")
        result = scan_text(text, public_legal=public_legal)
        if result.blocked:
            return AttachmentResult(True, reason=result.reason or "sensitive_pattern")
        return AttachmentResult(False, text=text, warning=warning)
    except Exception:
        return AttachmentResult(True, reason="uninspectable_file")


def combine_safe_text(
    *parts: str, max_chars: int = MAX_ATTACHMENT_TEXT, public_legal: bool = False
) -> str:
    """Join only screened text; prohibit silent truncation."""
    for p in parts:
        if scan_text(p, public_legal=public_legal).blocked:
            raise ValueError(BLOCK_NOTICE_SQ)
    text = "\n\n".join(p.strip() for p in parts if p and p.strip())
    if len(text) > max_chars:
        raise ValueError(
            "Materiali i përzgjedhur është shumë i gjatë për një kërkesë AI. "
            "Zgjidhni nenet ose fragmentin për analizë."
        )
    return text


def upload_block_message(reason: str) -> str:
    """Share a useful category, never a sensitive match or excerpt."""
    guidance = {
        "too_much_text": (
            "Dokumenti është më i gjatë se kufiri i përpunimit. "
            "Përdorni një akt ose fragment më të shkurtër."
        ),
        "file_size": (
            "Dokumenti tejkalon kufirin e ngarkimit (12 MB për akte ligjore) ose është bosh. "
            "Ngarkoni një version më të vogël të aktit publik."
        ),
        "uninspectable_file": (
            "PDF/DOCX/XLSX/PPTX nuk mund të lexohet plotësisht: mund të jetë i skanuar, "
            "i enkriptuar, me faqe pa tekst ose me format të pambështetur. "
            "Përdorni dokument me tekst të lexueshëm në PDF, DOCX, XLSX ose PPTX."
        ),
        "personal_contact": "U identifikua një adresë kontakti që nuk njihet si kontakt publik institucional. Kontrolloni burimin para ngarkimit.",
        "personal_identifier": "Dokumenti përmban një identifikues ose fushë personale të plotësuar; kontrolloni formularët dhe anekset.",
        "financial_identifier": "Dokumenti përmban një identifikues financiar të mundshëm; kontrolloni numrat e llogarive.",
        "credentials": "Dokumenti përmban të dhëna të mundshme autentikimi. Mos ngarkoni kredenciale.",
        "confidential_classification": "Dokumenti ka një shënim klasifikimi konfidencial. Përdorni versionin publik.",
        "sensitive_pattern": BLOCK_NOTICE,
        "filename": BLOCK_NOTICE,
    }
    return guidance.get(reason, BLOCK_NOTICE)
