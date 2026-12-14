"""Optional national-law mapping UI, called after EU-side Word generation."""
import hashlib
import re
import streamlit as st
from toc_analysis import national_evidence, analyse_unit, export_analysis
from privacy_guard import scan_text_fields

def render_analysis_inputs():
    """Show national uploads before any EU import or translation can stop the page."""
    full = st.toggle("Full ToC Analysis — analizë e plotë juridike",
        value=False,key="toc_full_mode")
    st.caption("Aktivizo për të plotësuar të shtatë kolonat. Pa aktivizim, krijohet vetëm ana e BE-së.")
    if not full:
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


def render_analysis(prepared, blank_word, translations, output_language, *, scope, files):
    if scope is None:
        return
    st.divider()
    st.subheader("Full ToC Analysis — analizë juridike paraprake")
    st.caption("Plotësimi i kolonave 3–7 nga aktet kombëtare të ngarkuara.")
    if not files:
        st.info("Ngarko të paktën një akt kombëtar për të filluar Full ToC.")
        return
    if len(files)>12:
        st.warning("Në këtë pilot mund të analizohen deri në 12 akte.")
        return
    descriptors=[]
    for i,file in enumerate(files,1):
        data=file.getvalue()
        digest=hashlib.sha256(data).hexdigest()
        st.write(f"{i}. {file.name}")
        act=st.text_input("Referenca e saktë: lloji, numri, data, titulli dhe versioni",
            key=f"toc_national_label_{i}_{digest[:16]}")
        version=st.radio("Statusi i dokumentit",["Në fuqi","Projektakt","Tekst i integruar i propozuar"],
            horizontal=True,key=f"toc_national_status_{i}_{digest[:16]}")
        if scope=="Legjislacioni në fuqi" and version!="Në fuqi":
            st.warning("Një projektakt nuk mund të përdoret si legjislacion në fuqi.")
            return
        if not act.strip():
            continue
        descriptors.append((file.name,data,act+" ["+version+"]",digest))
    if len(descriptors)!=len(files):
        st.info("Konfirmo referencën dhe versionin e çdo akti para analizës.")
        return
    consent_key=hashlib.sha256(repr((prepared.source_id,scope,[(d[2],d[3]) for d in descriptors])).encode()).hexdigest()[:20]
    confirmed=st.checkbox("Kam kontrolluar që aktet dhe versionet e ngarkuara mbulojnë kuadrin relevant të analizës.",key="toc_corpus_confirmed_"+consent_key)
    consent=st.checkbox("Autorizoj dërgimin e dispozitave të këtyre dokumenteve publike te Cloudflare Workers AI për analizë.",key="toc_legal_consent_"+consent_key)
    st.caption("Nuk bëhet verifikim automatik në QBZ/EUR-Lex në këtë version. Për kuadër të madh përdoret një listë kandidatësh; mungesa e një rezultati nuk provon mospërputhshmëri. Kontrolli i dytë është automatik, jo certifikim i pavarur njerëzor.")
    key=hashlib.sha256(repr((prepared.source_id,output_language,scope,confirmed,
          [(d[2],d[3],d[0]) for d in descriptors])).encode()).hexdigest()
    if st.session_state.get("toc_legal_key")!=key:
        st.session_state["toc_legal_key"]=key
        st.session_state["toc_legal_results"]={}
        st.session_state["toc_legal_running"]=False
        st.session_state["toc_legal_error"]=False
        st.session_state.pop("toc_legal_evidence",None)
    if not consent:
        st.session_state["toc_legal_running"]=False
        st.info("Konfirmo autorizimin për analizën AI; ende nuk është kryer analizë juridike.")
        return
    if "toc_legal_evidence" not in st.session_state:
        try:
            evidence=[]
            for i,(name,data,act,_) in enumerate(descriptors,1):
                evidence.extend(national_evidence(name,data,act,i))
            st.session_state["toc_legal_evidence"]=evidence
        except (ValueError,AssertionError):
            st.error("Një akt kombëtar nuk mund të strukturohet ose nuk kaloi kontrollin e burimit publik. Verifikoni dokumentet.")
            return
    evidence=st.session_state["toc_legal_evidence"]
    findings=st.session_state["toc_legal_results"]
    pending=[u for u in prepared.units if u.reference not in findings]
    st.caption(f"{len(evidence)} njësi kombëtare të identifikuara.")
    st.progress(len(findings)/len(prepared.units),text=f"Analizuar {len(findings)} / {len(prepared.units)} njësi të BE-së")
    if pending and not st.session_state["toc_legal_running"]:
        if st.session_state["toc_legal_error"]:
            st.error("Analiza u ndërpre (shërbimi AI ose kontrolli i evidencës). Rezultatet ekzistuese ruhen.")
        if st.button("Fillo analizën juridike" if not findings else "Vazhdo analizën juridike",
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
