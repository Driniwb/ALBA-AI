"""Optional post-ToC legislative drafting UI. No automatic drafting."""
import streamlit as st
from toc_legislative_drafting import collect_gaps,draft_row,DRAFT_REVISION
from toc_drafting_report import export_drafting_report
from toc_context import LegalTree
from toc_performance import RequestMetrics
from toc_ai_fallback import session_transport,service_message

def render_drafting(prepared,findings,evidence,audits,*,scope,confirmed,language,analysis_key):
    en=language=="en"
    if set(findings)!={u.reference for u in prepared.units} or not confirmed:
        return
    if not any(f.status in {"P","N"} for f in findings.values()):
        return
    try:
        gaps=collect_gaps(prepared.units,findings,evidence,audits,
                          confirmed=confirmed,language=language)
    except ValueError:
        st.caption("Legislative proposals require a complete decision audit." if en else
                   "Propozimet ligjore kërkojnë një gjurmë të plotë të vendimmarrjes.")
        return
    if not gaps:
        return
    key=(analysis_key,DRAFT_REVISION)
    state=st.session_state.get("toc_drafting_state")
    if state is None or state["key"]!=key:
        state={"key":key,"results":{},"running":False,"error":False}
        st.session_state["toc_drafting_state"]=state
    st.divider()
    st.subheader("Legislative drafting" if en else "Propozime për ndryshime ligjore")
    st.caption((f"{len(gaps)} identified legal gaps. Draft proposals in Albanian, separate from the baseline ToC."
                if en else f"{len(gaps)} kërkesa me mangësi. Propozimet në shqip ruhen veçmas nga ToC-ja bazë."))
    groups={}
    for gap in gaps:
        groups.setdefault(gap.eu_reference,[]).append(gap)
    pending=[u for u in prepared.units if u.reference in groups and u.reference not in state["results"]]
    if pending:
        if state["error"]:
            st.error(state.get("last_error") or ("Drafting interrupted. Completed proposals are retained." if en else
                     "Hartimi u ndërpre. Propozimet e përfunduara ruhen."))
        if not state["running"]:
            st.caption("Creating proposals sends public legal texts to Cloudflare Workers AI or, if configured, Google Gemini as fallback. Expert review is required."
                       if en else "Hartimi përdor tekstet juridike publike me Cloudflare Workers AI ose, kur është konfiguruar, Google Gemini si alternativë. Kërkohet kontroll i ekspertit.")
            label=("Resume drafting" if state["results"] else "Create legislative proposals") if en else (
                   "Vazhdo hartimin" if state["results"] else "Krijo propozimet ligjore")
            if st.button(label,key="toc_start_drafting",type="secondary"):
                state["running"]=True;state["error"]=False
                st.rerun()
        if state["running"]:
            st.progress(len(state["results"])/len(groups))
            u=pending[0]
            try:
                context,complete=LegalTree(prepared.units).context(u)
                if not complete:
                    raise ValueError("Essential legal context exceeds limit.")
                if "metrics" not in state:
                    state["metrics"]=RequestMetrics(post=session_transport(st.session_state,st.secrets))
                with st.spinner("Drafting and reviewing…" if en else "Po hartohen dhe kontrollohen propozimet…"):
                    result=draft_row(u,groups[u.reference],findings[u.reference],evidence,
                        audits[u.reference],eu_title=prepared.title,scope=scope,
                        account=st.secrets.get("CLOUDFLARE_ACCOUNT_ID",""),
                        token=st.secrets.get("CLOUDFLARE_API_TOKEN",""),context=context,post=state["metrics"])
                state["results"][u.reference]=result
            except Exception as exc:
                state["running"]=False;state["error"]=True
                state["last_error"]=service_message(exc,language)
            st.rerun()
    else:
        state["running"]=False
    if state["results"] or not state["running"]:
        # Local-only gap inventory is available before any drafting call.
        report=export_drafting_report(prepared.title,scope,gaps,state["results"],evidence,findings)
        st.download_button(("Download gap analysis and proposals (.docx)" if en else
                            "Shkarko analizën e mangësive dhe propozimet (.docx)"),
                           data=report,file_name="ALBA_Propozime_Ligjore_Draft.docx",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                           key="toc_drafting_download")
