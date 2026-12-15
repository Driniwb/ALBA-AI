"""ALBA ToC Builder: one directive upload, bilingual Word Table of Concordance.

The seven-column format is available in Albanian and English. Preambles
and recitals are not mapped as table rows. AI translation is used only when
the uploaded directive and selected output language differ.
"""
from __future__ import annotations

import hashlib
import importlib
import inspect
from dataclasses import replace
import streamlit as st

from toc_workflow import prepare_toc, export_word, TocImportError
from toc_existing import import_existing_toc
from toc_instruments import identify_pdf_instruments, extract_pdf_instrument
from privacy_guard import screen_upload
from toc_bilingual import translate_reviewed, TRANSLATION_REVISION
from toc_context import LegalTree
from toc_performance import RequestMetrics
from toc_ai_fallback import session_transport, service_message, provider_caption
from toc_builder import Provision
from toc_quality import TocQualityError
from privacy_guard import BLOCK_NOTICE, scan_text_fields
from ui_copy import friendly_error, toc_stage_error
from ui_theme import apply_theme

st.set_page_config(page_title="ALBA | ToC Builder", page_icon="📄", layout="wide")
apply_theme("TOC")
st.title("ToC Builder")

# Select the Word output language BEFORE any upload or processing.
# The control must stay visible even when a PDF fails to import.
output_choice = st.radio(
    "Gjuha e Tabelës së Përputhshmërisë / Output language",
    options=["Shqip", "English"],
    horizontal=True,
    key="toc_output_language",
)
output_language = "sq" if output_choice == "Shqip" else "en"

mode=st.radio("Mënyra e punës",["Basic ToC","Full ToC","Analyse Existing ToC"],horizontal=True,key="toc_work_mode")
existing_mode=mode=="Analyse Existing ToC"
source = st.file_uploader(
    "Ngarko tabelën ekzistuese ToC (Word)" if existing_mode else "Ngarko aktin e BE-së",
    type=["docx"] if existing_mode else ["pdf", "docx"],
    key="toc_existing_file" if existing_mode else "toc_source_file",
    help="Dokumenti duhet të jetë publik dhe të përmbajë tekst të lexueshëm.",
)
# Streamlit hot reload can retain an earlier helper module in sys.modules.
# Refresh a stale interface, but never let the optional analysis break Basic ToC.
def _load_analysis_ui():
    module = importlib.import_module("toc_analysis_ui")
    def compatible(value):
        return (
            getattr(value, "UI_REVISION", 0) >= 20
            and callable(getattr(value, "render_analysis_inputs", None))
            and callable(getattr(value, "render_analysis", None))
            and {"scope", "files"}.issubset(
                inspect.signature(value.render_analysis).parameters
            )
        )
    if not compatible(module):
        importlib.invalidate_caches()
        module = importlib.reload(module)
    if not compatible(module):
        raise ImportError("Incompatible Full ToC interface")
    return module


analysis_ui = None
analysis_scope, national_files = None, []
try:
    analysis_ui = _load_analysis_ui()
except (ImportError, AttributeError, TypeError, ValueError):
    st.warning(
        "Moduli Full ToC nuk u ngarkua. ToC bazë mbetet funksionale. "
        "Rihap aplikacionin pas përditësimit."
    )
if analysis_ui is not None and mode!="Basic ToC":
    analysis_scope, national_files = analysis_ui.render_analysis_inputs(force=True)

def render_optional_analysis(prepared, word, translations, output_language):
    if analysis_ui is None or analysis_scope is None:
        return
    analysis_ui.render_analysis(
        prepared, word, translations, output_language,
        scope=analysis_scope, files=national_files,
    )
if source is None:
    st.stop()


if existing_mode:
    if analysis_ui is None:
        st.stop()
    replace_existing=st.checkbox("Zëvendëso vlerësimet ekzistuese në kolonat 3–7 (nëse ka).",
                                  key="toc_existing_replace")
    data=source.getvalue()
    key=hashlib.sha256(data).hexdigest()
    identity=(key,source.name,output_language,replace_existing)
    try:
        if st.session_state.get("toc_existing_identity")!=identity:
            st.session_state["toc_existing_prepared"]=import_existing_toc(source.name,data,output_language,allow_replace=replace_existing)
            st.session_state["toc_existing_identity"]=identity
        prepared=st.session_state["toc_existing_prepared"]
    except ValueError as exc:
        # The importer returns only fixed public diagnostics and row numbers.
        st.error(str(exc))
        st.stop()
    st.write(f"**{prepared.title}** · {len(prepared.units)} njësi operative")
    st.caption("Kolonat 1–2 ruhen pa ripërkthim. Analiza përdor tekstin e tabelës së ngarkuar; origjinali dhe përkthimi nuk verifikohen automatikisht.")
    confirmed_source=st.checkbox("Konfirmoj se tabela përmban tekstin dhe versionin e aktit të BE-së që dua të analizoj.",
                                key="toc_existing_confirm_"+key[:20])
    if confirmed_source:
        analysis_ui.render_analysis(prepared,data,{},output_language,scope=analysis_scope,
                                   files=national_files,preserve_existing=True)
    else:
        st.session_state["toc_legal_running"]=False
    st.stop()

# The same full directive is reused across automatic translation reruns.
# Cache only within this user's session, not in a server-wide data cache.
file_bytes = source.getvalue()
original_id = hashlib.sha256(
    source.name.encode("utf-8") + b"\0" + file_bytes
).hexdigest()[:24]
chosen_instrument = None
instrument_options = ()
if source.name.lower().endswith(".pdf"):
    # Never parse public-document content for UI selection before the
    # privacy/file-size screening used for the regular import workflow.
    preflight = screen_upload(
        source.name, file_bytes, public_legal=True, max_chars=240000,
    )
    if not preflight.blocked:
        instrument_options = identify_pdf_instruments(source.name, file_bytes)

if instrument_options:
    st.info(
        "Ky PDF përmban një Vendim të Këshillit të BE-së dhe një "
        "projektvendim të veçantë të bashkëlidhur. Nenet 1 dhe 2 "
        "përsëriten ligjërisht sepse u përkasin dy akteve të ndryshme."
    )
    if st.session_state.get("toc_source_original_id") != original_id:
        st.session_state["toc_source_original_id"] = original_id
        st.session_state["toc_instrument_choice"] = ""
    instrument_by_key = {
        option.key: option for option in instrument_options
    }
    selected_key = st.selectbox(
        "Cilin akt dëshiron të vendosësh në tabelën e përputhshmërisë?",
        [""] + list(instrument_by_key),
        format_func=lambda value: (
            "— Përzgjidh aktin —" if not value
            else instrument_by_key[value].label
        ),
        key="toc_instrument_choice",
    )
    if not selected_key:
        st.caption(
            "Duhet një përzgjedhje e shprehur: ALBA nuk mund të bashkojë "
            "numërtimin e dy akteve dhe nuk vendos vetë në vendin tënd."
        )
        st.stop()
    chosen_instrument = instrument_by_key[selected_key]
    if chosen_instrument.is_draft:
        st.warning(
            "DRAFT: ky është projektvendimi i bashkëlidhur me Vendimin "
            "e Këshillit të BE-së, jo një vendim i miratuar i Këshillit "
            "të Stabilizim-Asociimit. Rezultati është draft teknik."
        )
    file_bytes = extract_pdf_instrument(
        source.name, file_bytes, chosen_instrument,
    )

file_id = hashlib.sha256(
    source.name.encode("utf-8") + b"\0" + file_bytes
).hexdigest()[:24]
prepared_cache_id = "v6:"+file_id
if st.session_state.get("toc_prepared_source") != prepared_cache_id:
    try:
        prepared_source = prepare_toc(source.name, file_bytes)
        if chosen_instrument is not None:
            prepared_source = replace(
                prepared_source,
                title=chosen_instrument.title,
                warnings=prepared_source.warnings + (
                    "Ky dokument është përzgjedhur si akt i veçantë "
                    "nga një PDF që përmban më shumë se një akt.",
                ) + (
                    (
                        "DRAFT: Projektvendimi i bashkëlidhur nuk "
                        "është konfirmuar si akt i miratuar.",
                    ) if chosen_instrument.is_draft else ()
                ),
            )
    except TocImportError as exc:
        # The message is a fixed, reviewed explanation, not an echo of the
        # uploaded text, source file path or a raw parser exception.
        st.error(str(exc))
        st.stop()
    except (ValueError, AssertionError) as exc:
        st.error(toc_stage_error(exc,"import"))
        st.stop()
    st.session_state["toc_prepared_source"] = prepared_cache_id
    st.session_state["toc_prepared_data"] = prepared_source
prepared = st.session_state["toc_prepared_data"]

st.write(
    f"**{prepared.title}** · "
    f"Burimi: {'Shqip' if prepared.language == 'sq' else 'English'} · "
    f"{len(prepared.units)} njësi operative"
)
# Identity uncertainty must be visible rather than hidden in the notes.
if any(note.startswith("Identiteti i aktit nuk u konfirmua")
       for note in prepared.warnings) and chosen_instrument is None:
    st.warning(
        "Numri i aktit nuk u konfirmua nga titulli i dokumentit. "
        "Shfaqet emri i skedarit, jo një numër i marrë nga citimet. "
        "Kontrolloni dokumentin origjinal."
    )
# Routine extraction diagnostics are kept in the exported draft, not the UI.
# Preserve warnings that materially affect completeness or legal identity.
for note in prepared.warnings:
    if any(marker in note.casefold() for marker in (
        "draft:", "cannot be reproduced", "cannot be preserved",
        "cannot be read", "unreadable", "omitted images",
        "nuk mund të riprodho", "nuk mund të lexo",
    )):
        st.warning(note)

def cached_word(prepared, translations=None, display_title=None):
    # Session-local cache; exact content, language and revision bind the bytes.
    key=(prepared_cache_id,TRANSLATION_REVISION,output_language,display_title,
         tuple(sorted((translations or {}).items())))
    if st.session_state.get("toc_blank_word_key")!=key:
        word=export_word(prepared,translations,output_language=output_language,display_title=display_title)
        st.session_state["toc_blank_word_key"]=key
        st.session_state["toc_blank_word_bytes"]=word
    return st.session_state["toc_blank_word_bytes"]

if prepared.language == output_language:
    # Direct copy in the requested output language: no AI needed.
    try:
        document = cached_word(prepared)
    except (ValueError, AssertionError) as exc:
        st.error(friendly_error(exc, context="toc"))
        st.stop()
    if analysis_scope is None:
        st.download_button(
            "Shkarko ToC në Word (.docx)",
            data=document,
            file_name=(
                "ALBA_Table_of_Concordance_EN.docx" if output_language == "en"
                else "ALBA_ToC_Tabela_e_Perputhshmerise.docx"
            ),
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            type="primary",
            use_container_width=True,
        )
    render_optional_analysis(prepared, document, {}, output_language)
    st.stop()

# English directives need an explicit user click to transmit public source
# provisions to Cloudflare Workers AI. Do not add extra configuration fields.
def _secret(name: str) -> str:
    try:
        value = st.secrets.get(name, "")
        return value.strip() if isinstance(value, str) else ""
    except Exception:
        return ""

account_id = _secret("CLOUDFLARE_ACCOUNT_ID")
api_token = _secret("CLOUDFLARE_API_TOKEN")
if not account_id or not api_token:
    st.error("Përkthimi AI nuk është i konfiguruar në ALBA.")
    st.stop()

selected_translation = ("v7", TRANSLATION_REVISION, prepared.source_id, output_language)
if st.session_state.get("toc_single_source_id") != selected_translation:
    st.session_state["toc_single_source_id"] = selected_translation
    st.session_state["toc_single_translations"] = {}
    st.session_state["toc_single_running"] = False
    st.session_state["toc_single_error"] = None
    st.session_state["toc_single_checks"] = {}
    st.session_state["toc_single_repair"] = {}
    st.session_state.pop("toc_eu_display_title",None)
    st.session_state["toc_translation_tree"]=LegalTree(prepared.units)
    st.session_state["toc_eu_translation_metrics"]=RequestMetrics(post=session_transport(st.session_state,st.secrets))

st.caption(provider_caption(session_transport(st.session_state,st.secrets),output_language))
translations = st.session_state["toc_single_translations"]
pending = [unit for unit in prepared.units if not translations.get(unit.reference, "").strip()]
done = len(prepared.units) - len(pending)

if pending or not st.session_state.get("toc_eu_display_title"):
    st.progress(
        done / len(prepared.units),
        text=f"Përkthyer {done} nga {len(prepared.units)} njësi në {output_choice}",
    )
    if not st.session_state["toc_single_running"]:
        if st.session_state.get("toc_single_error"):
            st.error(st.session_state["toc_single_error"])
        st.caption("Përkthimi i teksteve juridike publike përdor Cloudflare Workers AI dhe, kur është konfiguruar, Google Gemini si alternativë. Mos ngarko dokumente konfidenciale.")
        label = "Krijo ToC në Word" if not done else "Vazhdo konvertimin"
        if st.button(label, type="primary", use_container_width=True):
            st.session_state["toc_single_error"] = None
            st.session_state["toc_single_running"] = True
            st.rerun()

    if st.session_state["toc_single_running"]:
        # One click starts the whole conversion. Short batches permit UI
        # updates and retaining successfully translated units across reruns.
        with st.spinner(f"Po përkthehet direktiva në {output_choice}…"):
            # The title is a separate reviewed translation, not a legal unit.
            title_pending=not st.session_state.get("toc_eu_display_title")
            title_unit=Provision("Act title",prepared.title)
            for unit in ([title_unit] if title_pending else [])+pending[:(2 if title_pending else 3)]:
                try:
                    legal_context="" if unit is title_unit else "\n\n".join(p.reference+"\n"+p.text for p in st.session_state["toc_translation_tree"].ancestors(unit))
                    repair=st.session_state.get("toc_single_repair",{})
                    result, checks = translate_reviewed(
                        unit, account_id=account_id, api_token=api_token,
                        target_language=output_language,legal_context=legal_context,
                        post=st.session_state["toc_eu_translation_metrics"],
                        initial_feedback=repair.get(unit.reference,""),
                    )
                    if scan_text_fields(result, public_legal=True).blocked:
                        raise ValueError(BLOCK_NOTICE)
                    st.session_state.setdefault("toc_single_repair",{}).pop(unit.reference,None)
                    if unit is title_unit:
                        st.session_state["toc_eu_display_title"]=result
                    else:
                        translations[unit.reference] = result
                        st.session_state["toc_single_checks"][unit.reference] = checks
                except (ValueError, AssertionError) as exc:
                    if isinstance(exc,TocQualityError):
                        feedback=getattr(exc,"resume_feedback","")
                        if feedback:
                            st.session_state.setdefault("toc_single_repair",{})[unit.reference]=feedback
                    st.session_state["toc_single_error"] = toc_stage_error(exc,"translation",unit.reference)
                    st.session_state["toc_single_running"] = False
                    break
        st.session_state["toc_single_translations"] = translations
        if st.session_state["toc_single_running"]:
            # Continue automatically until every source provision is done;
            # do not require the user to operate a batch selector.
            st.rerun()
        else:
            st.rerun()
    st.stop()

try:
    result = cached_word(prepared,translations,st.session_state["toc_eu_display_title"])
except TocQualityError as exc:
    st.error(str(exc))
    st.caption("Eksporti Word u bllokua për të shmangur një draft me gabime të identifikueshme.")
    st.stop()
except (ValueError, AssertionError) as exc:
    st.error(friendly_error(exc, context="toc"))
    st.stop()

checks = st.session_state.get("toc_single_checks", {})
flagged = {key: value for key, value in checks.items() if value}
if flagged:
    st.warning(
        "Disa referenca ose numra duhen verifikuar kundrejt direktivës origjinale."
    )
    with st.expander("Kontrollet e përkthimit"):
        for key, issues in flagged.items():
            for issue in issues:
                st.write(f"{key}: {issue}")

if analysis_scope is None:
    st.download_button(
        "Shkarko ToC në Word (.docx)",
        data=result,
        file_name=(
            "ALBA_Table_of_Concordance_EN.docx" if output_language == "en"
            else "ALBA_ToC_Tabela_e_Perputhshmerise.docx"
        ),
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        type="primary",
        use_container_width=True,
    )

render_optional_analysis(prepared, result, translations, output_language)
