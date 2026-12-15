"""English-only user-facing UI copy for errors from Albanian drafting backends.

The underlying legal-writing and communication prompts remain in Albanian,
because ALBA's *output* is intended to be Albanian. Internal exceptions are
not rendered verbatim to avoid exposing source text or inconsistent languages.
"""
from privacy_guard import BLOCK_NOTICE, BLOCK_NOTICE_SQ


def friendly_error(error: Exception | str, *, context: str = "general") -> str:
    message = str(error)
    if message == BLOCK_NOTICE_SQ or "ALBA e bllokoi" in message:
        return BLOCK_NOTICE
    if "Cloudflare" in message or "shërbimi AI" in message:
        return "The AI service could not complete the request. Check its configuration or try again."
    if "tejkalon" in message or "too long" in message or "shumë i gjatë" in message:
        return "The supplied text is too long. Select a shorter section."
    if "Mungon përkthimi" in message:
        return "Some selected provisions have no translation yet. Complete them before exporting."
    if "rreshta bosh" in message or "shtatë kolona" in message or "7 kolona" in message:
        return "The blank Word ToC template must use the required seven-column layout."
    if context == "template":
        return (
            "The Word template could not be processed. Upload a blank seven-column "
            "DOCX, not a completed concordance table."
        )
    if context == "toc":
        return (
            "The directive could not be processed. Check the file type, "
            "article structure, or choose a shorter text-based document."
        )
    if context == "communication":
        return "The draft could not be generated. Check the input and try again."
    return "The request could not be processed. Check the text and attachment."


def toc_stage_error(error,stage,reference=""):
    """Public, stage-specific diagnostics. Never echo arbitrary exceptions."""
    from toc_quality import TocQualityError
    from toc_ai_fallback import service_message
    if isinstance(error,TocQualityError):
        feedback=getattr(error,"repair_feedback","")
        return str(error)+("\nVërejtja e kontrollit automatik (për verifikim): "+feedback if feedback else "")
    service=service_message(error)
    if service:
        return service
    message=str(error)
    if message in {BLOCK_NOTICE,BLOCK_NOTICE_SQ} or "ALBA e bllokoi" in message:
        return BLOCK_NOTICE
    labels={"import":"Leximi i dokumentit","translation":"Përkthimi",
            "review":"Kontrolli dygjuhësh","word":"Eksporti Word"}
    label=labels.get(stage,"Përpunimi")
    ref=TocQualityError([],reference=reference).reference
    if ref:
        label+=" — "+("Titulli i aktit" if ref=="Act title" else ref)
    if "Translation context exceeds" in message:
        detail="Konteksti prindëror ose udhëzimet e korrigjimit tejkalojnë kufirin teknik."
    elif "Modeli nuk ktheu tekst" in message:
        detail="Modeli nuk ktheu tekst të përdorshëm."
    elif "Përgjigjja e shërbimit AI ka format" in message or "Përgjigjja e modelit nuk mund" in message:
        detail="Formati i përgjigjes së modelit nuk njihet."
    elif "Përkthimi u ndërpre" in message:
        detail="Përgjigjja e modelit u ndërpre për shkak të kufirit të tekstit."
    elif "Shërbimi AI nuk e pranoi" in message:
        detail="Shërbimi AI e refuzoi kërkesën."
    elif "nuk u përgjigj në kohë" in message or "Problem lidhjeje" in message:
        detail="Shërbimi AI nuk u përgjigj; provo vazhdimin."
    elif "Public legal content screening failed" in message:
        detail="Kontrolli i sigurisë nuk lejoi dërgimin te modeli rezervë."
    elif "Titulli i direktivës" in message:
        detail="Titulli i aktit është bosh ose tejkalon kufirin teknik."
    elif "provision references are not unique" in message:
        detail="Referencat e dispozitave përsëriten pas përshtatjes së gjuhës."
    elif "Provision text changed" in message:
        detail="Teksti në Word nuk përputhet me tekstin e përgatitur."
    elif "Provision reference changed" in message:
        detail="Referenca ka ndryshuar gjatë krijimit të Word-it."
    elif "Mungon përkthimi" in message:
        detail="Disa dispozita nuk janë përkthyer ende."
    else:
        import re
        http=re.search(r"\bHTTP (\d{3})\b",message)
        if http and stage in {"translation","review"}:
            detail="Shërbimi AI refuzoi kërkesën (HTTP "+http.group(1)+")."
        elif stage=="word":
            detail="Kontrolli i strukturës së dokumentit Word nuk kaloi."
        elif stage=="import":
            detail="Përpunimi strukturor i burimit nuk përfundoi."
        else:
            detail="Kërkesa nuk përfundoi; nuk është konfirmuar një gabim në skedarin burimor."
    return label+": "+detail
