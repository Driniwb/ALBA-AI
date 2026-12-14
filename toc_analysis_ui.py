"""Optional national-law mapping UI, called after EU-side Word generation."""
import hashlib
import re
import streamlit as st
from toc_analysis import national_evidence, analyse_unit, export_analysis
from privacy_guard import screen_upload, scan_text_fields, upload_block_message
from toc_builder import extract_document

UI_REVISION = 3

def render_analysis_inputs():
    """Show national uploads before any EU import or translation can stop the page."""
    full = st.toggle("Full ToC Analysis — analizë e plotë juridike",
        value=False,key="toc_full_mode")
    if not full:
        st.session_state["toc_legal_running"]=False
        return None, []
    scope=st.radio("Objekti i analizës",[
        "Legjislacioni në fuqi",
        "Projektakt",
        "Kuadri i propozuar pas integrimit të ndryshimeve",
    ],key="toc_legal_scope")
    if scope.startswith("Kuadri"):
        st.info("Ngarko tekstin e plotë të aktit bazë me ndryshimet e integruara.")
    files=st.file_uploader("Ngarko aktet kombëtare (PDF ose Word)",
        type=["pdf","docx"],accept_multiple_files=True,key="toc_national_files",
        help="Ngarko një ose disa akte shqiptare; analiza përdor vetëm dokumentet e ngarkuara.")
    return scope, files


def national_reference_from_text(text):
    """Extract an opening Albanian act identifier, never a number cited in its body."""
    # PDF text layers sometimes space every letter in a centred act heading.
    # Normalize only standalone known headings in the identification copy.
    # Never alter the normative text that is used in analysis or exported.
    kinds = ("UDHËZIM", "UDHEZIM", "LIGJ", "VENDIM", "URDHËR",
             "URDHER", "RREGULLORE", "DEKRET", "AKT NORMATIV")
    heading_map = {kind.replace(" ", ""): kind for kind in kinds}
    def normalize_heading(match):
        line = match.group(0)
        key = re.sub(r"\s+", "", line).upper()
        return heading_map.get(key, line)
    text = re.sub(r"(?m)^[ \t]*[A-Za-zËëÇç](?:[ \t]+[A-Za-zËëÇç]){2,25}[ \t]*$",
                  normalize_heading, text.replace("\u00a0", " "))
    opening = re.split(r"(?im)^[ \t]*(?:Në zbatim të|Në mbështetje të|UDHËZOJ|VENDOSI|Neni\s+\d+)\b", text[:6000], maxsplit=1)[0]
    match = re.search(
        r"(?im)^[ \t]*(?P<kind>LIGJ|UDH[ËE]ZIM|VENDIM|URDH[ËE]R|RREGULLORE|"
        r"DEKRET|AKT NORMATIV)[ \t\n]+"
        r"(?:nr\.?\s*)?(?P<num>\d+(?:[/\-]\d+)?)\s*,?\s*"
        r"dat[ëe]\s*(?P<date>\d{1,2}[./]\d{1,2}[./]\d{4})",
        opening)
    if not match:
        return ""
    label = " ".join(match.group().split())
    # A clearly separated quoted title is optional; never invent missing text.
    tail=opening[match.end():]
    title=re.match(r'[\s,]*[“"]([^”"\n]{3,250})[”"]',tail)
    if title:
        label += " “"+title.group(1)+"”"
    else:
        # A cover title introduced by a standalone Mbi is also explicit.
        cover=re.match(r"\s*Mbi[ \t]*\n(?P<title>[^\n]+(?:\n[ \t]*[^\n]+){0,3})",tail,re.I)
        if cover:
            label += " "+" ".join(cover.group(0).split())
    return label


def _local_reference(filename, data):
    checked=screen_upload(filename,data,public_legal=True,max_chars=240000)
    if checked.blocked:
        return "",upload_block_message(checked.reason)
    try:
        return national_reference_from_text(extract_document(filename,data).text),""
    except (ValueError,AssertionError):
        return "","Dokumenti nuk mund të lexohet. Kontrolloni formatin e skedarit."


def render_analysis(prepared, blank_word, translations, output_language, *, scope, files):
    if scope is None:
        return
    en = output_language == "en"
    create_label = "Create ToC" if en else "Krijo ToC"
    st.subheader("Concordance analysis" if en else "Analiza e përputhshmërisë")
    if not files:
        st.session_state["toc_legal_running"]=False
        st.warning("Upload at least one national act." if en else "Ngarko të paktën një akt shqiptar.")
        st.button(create_label,disabled=True,key="toc_start_analysis",type="primary")
        return
    if len(files)>12:
        st.error("Maksimumi 12 akte kombëtare.")
        return
    descriptors=[]
    problems=[]
    for i,file in enumerate(files,1):
        data=file.getvalue()
        digest=hashlib.sha256(data).hexdigest()
        cache_key="toc_national_metadata_v3_"+digest
        if cache_key not in st.session_state:
            st.session_state[cache_key]=_local_reference(file.name,data)
        suggested,problem=st.session_state[cache_key]
        if problem:
            problems.append(f"Akti {i}: {problem}")
            continue
        if suggested:
            st.write(f"{i}. {suggested}")
            with st.expander("Ndrysho referencën" if len(files)==1 else f"Ndrysho referencën — akti {i}"):
                act=st.text_input("Referenca e aktit",value=suggested,
                    key=f"toc_national_label_v3_{i}_{digest[:16]}")
        else:
            act=st.text_input(f"Referenca e aktit {i} — {file.name}",value="",
                key=f"toc_national_label_v3_{i}_{digest[:16]}",
                placeholder="Lloji, numri, data dhe titulli")
            if not act.strip():
                problems.append(f"Akti {i}: numri dhe data nuk u identifikuan nga titulli.")
        # The already selected scope supplies the default status; mixed
        # corpora can be labelled individually, without asserting verification.
        if scope=="Legjislacioni në fuqi":
            version="Në fuqi (sipas objektit të zgjedhur)"
        else:
            options=["Projektakt","Në fuqi","Tekst i integruar i propozuar"]
            with st.expander(f"Statusi i aktit {i}"):
                version=st.radio("Statusi",options,
                    index=2 if scope.startswith("Kuadri") else 0,
                    key=f"toc_national_status_v2_{i}_{digest[:16]}")
        if act.strip():
            descriptors.append((file.name,data,act.strip()+" ["+version+"]",digest))
    for problem in problems:
        st.warning(problem)
    ready=not problems and len(descriptors)==len(files)
    if not ready:
        st.error("Resolve the national document issue shown above before creating the ToC." if en else "Zgjidh problemin e dokumentit kombëtar të treguar më sipër për të krijuar ToC.")
        st.session_state["toc_legal_running"]=False
        st.button(create_label,disabled=True,key="toc_start_analysis",type="primary")
        return
    consent_key=hashlib.sha256(repr((prepared.source_id,scope,[(d[2],d[3]) for d in descriptors])).encode()).hexdigest()[:20]
    with st.expander("Opsione të analizës"):
        confirmed=st.checkbox("Aktet e ngarkuara mbulojnë kuadrin relevant ligjor",
            key="toc_corpus_confirmed_v2_"+consent_key)
        st.caption("Pa këtë konfirmim, mungesa e evidencës nuk klasifikohet si mospërputhje.")
    key=hashlib.sha256(repr((prepared.source_id,output_language,scope,confirmed,
          [(d[2],d[3],d[0]) for d in descriptors])).encode()).hexdigest()
    if st.session_state.get("toc_legal_key")!=key:
        st.session_state["toc_legal_key"]=key
        st.session_state["toc_legal_results"]={}
        st.session_state["toc_legal_running"]=False
        st.session_state["toc_legal_error"]=False
        st.session_state["toc_legal_authorized"]=False
        st.session_state.pop("toc_legal_evidence",None)
    if not st.session_state.get("toc_legal_authorized"):
        st.caption("By selecting Create ToC, you authorise analysis of these public legal texts by Cloudflare Workers AI. The result is a legal draft." if en else "Me klikimin e Krijo ToC autorizon analizën e këtyre akteve publike te Cloudflare Workers AI. Rezultati është draft juridik.")
        if st.button(create_label,key="toc_start_analysis",type="primary",use_container_width=True):
            st.session_state["toc_legal_authorized"]=True
            st.session_state["toc_legal_running"]=True
            st.rerun()
        return
    if "toc_legal_evidence" not in st.session_state:
        try:
            evidence=[]
            for i,(name,data,act,_) in enumerate(descriptors,1):
                evidence.extend(national_evidence(name,data,act,i))
            st.session_state["toc_legal_evidence"]=evidence
        except (ValueError,AssertionError):
            st.error("Një akt kombëtar nuk mund të strukturohet. Kontrolloni tekstin, nenet ose anekset.")
            st.session_state["toc_legal_running"]=False
            if st.button("Provo përsëri",key="toc_retry_import"):
                st.session_state["toc_legal_authorized"]=False
                st.rerun()
            return
    evidence=st.session_state["toc_legal_evidence"]
    findings=st.session_state["toc_legal_results"]
    pending=[u for u in prepared.units if u.reference not in findings]
    st.caption(f"{len(evidence)} njësi kombëtare të identifikuara.")
    st.progress(len(findings)/len(prepared.units),text=f"Analizuar {len(findings)} / {len(prepared.units)} njësi të BE-së")
    if pending and not st.session_state["toc_legal_running"]:
        if st.session_state["toc_legal_error"]:
            st.error("Analiza u ndërpre (shërbimi AI ose kontrolli i evidencës). Rezultatet ekzistuese ruhen.")
        if st.button(create_label if not findings else ("Resume analysis" if en else "Vazhdo analizën"),
                     key="toc_start_analysis",type="primary"):
            st.session_state["toc_legal_running"]=True
            st.session_state["toc_legal_error"]=False
            st.rerun()
    if pending and st.session_state["toc_legal_running"]:
        try:
            account=st.secrets.get("CLOUDFLARE_ACCOUNT_ID","")
            token=st.secrets.get("CLOUDFLARE_API_TOKEN","")
            u=pending[0]
            base=re.match(r"^(?:Neni\s+)?(\d+[a-z]?)\b",u.reference,re.I)
            related=[v.text for v in prepared.units if v.reference!=u.reference and base and re.match(r"^(?:Neni\s+)?"+re.escape(base.group(1))+r"(?:\.|$)",v.reference,re.I)]
            context="\n\n".join(related)
            if len(context)>12000:
                context=""  # avoid silently truncating a provision
            findings[u.reference]=analyse_unit(u,(translations or {}).get(u.reference,""),
                evidence,account=account,token=token,scope=scope,
                corpus_confirmed=confirmed,language=output_language,eu_context=context)
        except Exception:
            # Do not expose document text, credentials or remote errors.
            st.session_state["toc_legal_running"]=False
            st.session_state["toc_legal_error"]=True
        st.rerun()
    if findings:
        if not pending:
            st.session_state["toc_legal_running"]=False
        counts={s:sum(f.status==s for f in findings.values()) for s in ("F","P","N","N/A","")}
        st.write(" · ".join(f"{s or 'Për verifikim'}: {n}" for s,n in counts.items()))
        if pending:
            st.warning("Draft i pjesshëm: njësitë e paanalizuara mbeten pa klasifikim.")
        try:
            word=export_analysis(blank_word,prepared.units,findings,evidence,scope=scope,language=output_language)
        except (ValueError,AssertionError):
            st.error("Eksporti u bllokua nga kontrolli i integritetit.")
            return
        st.download_button("Shkarko draftin e pjesshëm" if pending else "Shkarko Full ToC — draft për kontroll juridik",data=word,
            file_name="ALBA_Partial_ToC_Draft.docx" if pending else "ALBA_Full_ToC_Draft.docx",mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            key="toc_full_download")
