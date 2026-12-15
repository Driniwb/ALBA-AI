"""Optional national-law mapping UI, called after EU-side Word generation."""
import hashlib
import re
import streamlit as st
import importlib
import toc_analysis
if getattr(toc_analysis, "ANALYSIS_REVISION", 0) < 16:
    toc_analysis = importlib.reload(toc_analysis)
from toc_analysis import national_evidence, analyse_unit_structured, export_analysis, act_identity
from toc_bilingual import evidence_languages, translate_selected, translate_labels
from toc_retrieval import LegalIndex
from toc_context import LegalTree
from toc_progressive import PreparedCorpus
from toc_article_map import ArticleMap
from toc_performance import run_batch, BATCH_ROWS, RequestMetrics
from toc_ai_fallback import session_transport, service_message
from privacy_guard import screen_upload, scan_text_fields, upload_block_message
from toc_builder import extract_document

UI_REVISION = 20

def render_analysis_inputs(*,force=False):
    """Show national uploads before any EU import or translation can stop the page."""
    full = force or st.toggle("Full ToC Analysis — analizë e plotë juridike",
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
    opening = re.split(r"(?im)^[ \t]*(?:Në zbatim të|Në mbështetje të|UDHËZOJ|VENDOSI|Neni\s+\d+)\b", text[:12000], maxsplit=1)[0]
    match = re.search(
        r"(?im)^[ \t]*(?P<kind>LIGJ|UDH[ËE]ZIM|VENDIM|URDH[ËE]R|RREGULLORE|"
        r"DEKRET|AKT NORMATIV)[ \t\n]+"
        r"(?:nr\.?\s*)?(?P<num>\d+(?:[/\-]\d+)?)\s*,?\s*"
        r"dat[ëe]\s*(?P<date>\d{1,2}[./]\d{1,2}[./]\d{4})",
        opening)
    if not match:
        # Consolidated laws can have a number/year heading without the
        # original adoption date. Preserve the verified title and amendment.
        consolidated=re.search(r"(?im)^[ \t]*LIGJ[ \t]*\n[ \t]*Nr\.?[ \t]*(\d+/\d{4})[ \t]*\n[ \t]*([A-ZËÇ][^\n]{2,180})",opening)
        if not consolidated:
            return ""
        label="Ligj nr. "+consolidated.group(1)+" — "+re.sub(r"\d+$","",consolidated.group(2).strip()).strip()
        amendment=re.search(r"(?im)^[ \t]*\((Ndryshuar me ligjin nr\. [^\n()]{1,180})\)",opening[consolidated.end():])
        if amendment:
            label+=" ("+amendment.group(1)+")"
        return label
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
    checked=screen_upload(filename,data,public_legal=True,max_chars=400000)
    if checked.blocked:
        return "",upload_block_message(checked.reason)
    try:
        return national_reference_from_text(extract_document(filename,data,max_chars=400000).text),""
    except (ValueError,AssertionError):
        return "","Dokumenti nuk mund të lexohet. Kontrolloni formatin e skedarit."


def render_analysis(prepared, blank_word, translations, output_language, *, scope, files, preserve_existing=False):
    if scope is None:
        return
    en = output_language == "en"
    create_label = ("Analyse existing ToC" if en else "Analizo tabelën ekzistuese") if preserve_existing else ("Create ToC" if en else "Krijo ToC")
    st.subheader("Concordance analysis" if en else "Analiza e përputhshmërisë")
    if not files:
        st.session_state["toc_legal_running"]=False
        st.warning("Upload at least one national act." if en else "Ngarko të paktën një akt shqiptar.")
        return
    if len(files)>12:
        st.error("Maximum 12 national acts." if en else "Maksimumi 12 akte kombëtare.")
        return

    # Render the primary action before screening and reading national documents.
    uploads=[(file.name,file.getvalue()) for file in files]
    fingerprints=[(name,hashlib.sha256(data).hexdigest()) for name,data in uploads]
    input_key=hashlib.sha256(repr((UI_REVISION,prepared.source_id,scope,output_language,
                                 fingerprints,preserve_existing)).encode()).hexdigest()
    confirmed=st.checkbox(
        "The uploaded acts cover all relevant national legislation"
        if en else "Aktet e ngarkuara mbulojnë të gjithë legjislacionin kombëtar relevant",
        key="toc_corpus_v4_"+input_key[:20],
        help="Optional. Missing evidence is not automatically a legal gap."
        if en else "Opsionale. Mungesa e evidencës nuk nënkupton automatikisht mangësi juridike.")
    exhaustive=False
    if confirmed:
        exhaustive=st.checkbox("Full-corpus screening for gap findings (more AI requests)" if en else
            "Shqyrtim i plotë i kuadrit për klasifikimet P/N (më shumë kërkesa AI)",
            value=False,key="toc_exhaustive_"+input_key[:20])
    st.caption(("Full screening examines every uploaded provision per EU unit." if en else
                "Shqyrtimi i plotë kontrollon çdo dispozitë të ngarkuar për çdo njësi të BE-së.") if exhaustive else
               ("Targeted analysis: local article mapping, evidence-based assessment and review. Unconfirmed gaps remain unresolved." if en else
                "Analizë e orientuar: kërkim lokal sipas nenit, vlerësim mbi evidencën dhe kontroll juridik. Boshllëqet e pakonfirmuara mbeten për verifikim."))
    key=hashlib.sha256(repr((input_key,confirmed,exhaustive)).encode()).hexdigest()
    if st.session_state.get("toc_legal_key")!=key:
        st.session_state["toc_legal_key"]=key
        st.session_state["toc_legal_results"]={}
        st.session_state["toc_legal_running"]=False
        st.session_state["toc_legal_error"]=False
        st.session_state["toc_legal_authorized"]=False
        for field in ("toc_legal_evidence","toc_legal_descriptors","toc_legal_metadata","toc_retrieval_index",
                      "toc_national_display","toc_national_labels","toc_national_languages","toc_pending_finding",
                      "toc_prepared_corpus","toc_eu_tree","toc_row_checkpoints","toc_assessed_rows",
                      "toc_decision_audits","toc_request_metrics","toc_drafting_state","toc_ai_last_error","toc_article_map"):
            st.session_state.pop(field,None)
    if not st.session_state.get("toc_legal_authorized"):
        st.caption("By selecting Create ToC, you authorise analysis and, where needed, translation of these public legal texts by Cloudflare Workers AI or, if configured, Google Gemini as fallback. Public texts only."
                   if en else "Me klikimin e Krijo ToC autorizon analizën dhe, kur nevojitet, përkthimin e këtyre akteve publike te Cloudflare Workers AI ose, kur është konfiguruar, Google Gemini si alternativë. Vetëm tekste publike.")
        if not st.button(create_label,key="toc_start_analysis",type="primary",use_container_width=True):
            return
        st.session_state["toc_legal_authorized"]=True
        st.session_state["toc_legal_running"]=True
        st.session_state["toc_legal_error"]=False
        st.rerun()

    if "toc_legal_descriptors" not in st.session_state:
        if "toc_legal_metadata" not in st.session_state:
            with st.spinner("Reading national legislation…" if en else "Po lexohen aktet shqiptare…"):
                metadata=[]
                for name,data in uploads:
                    try:
                        metadata.append(_local_reference(name,data))
                    except Exception:
                        metadata.append(("", "The document could not be read." if en else "Dokumenti nuk mund të lexohet."))
                st.session_state["toc_legal_metadata"]=metadata
        descriptors=[]
        needs_confirmation=False
        for i,((name,data),(_,digest),(suggested,problem)) in enumerate(
                zip(uploads,fingerprints,st.session_state["toc_legal_metadata"]),1):
            if problem:
                st.error(f"{name}: {problem}")
                st.session_state["toc_legal_running"]=False
                if st.button("Retry document reading" if en else "Provo përsëri leximin",key="toc_retry_metadata"):
                    st.session_state.pop("toc_legal_metadata",None)
                    st.session_state["toc_legal_authorized"]=False
                    st.rerun()
                return
            act=suggested
            if not act:
                needs_confirmation=True
                act=st.text_input(("Act reference" if en else "Referenca e aktit")+" — "+name,
                    key=f"toc_manual_reference_v4_{i}_{digest[:16]}")
            if scope=="Legjislacioni në fuqi":
                version="Në fuqi (sipas objektit të zgjedhur)"
            else:
                needs_confirmation=True
                options=["Projektakt","Në fuqi","Tekst i integruar i propozuar"]
                version=st.radio(("Document status" if en else "Statusi i aktit")+" — "+name,
                    options,index=2 if scope.startswith("Kuadri") else 0,
                    key=f"toc_national_status_v4_{i}_{digest[:16]}")
            if act.strip():
                descriptors.append((name,data,act.strip()+" ["+version+"]",digest))
        if len(descriptors)!=len(uploads):
            st.session_state["toc_legal_running"]=False
            st.warning("Enter the missing act reference." if en else "Plotëso referencën që mungon.")
            return
        if needs_confirmation:
            st.session_state["toc_legal_running"]=False
            if not st.button("Confirm and create ToC" if en else "Konfirmo dhe krijo ToC",
                             key="toc_confirm_metadata",type="primary"):
                return
        st.session_state["toc_legal_descriptors"]=descriptors
        st.session_state["toc_legal_running"]=True
    descriptors=st.session_state["toc_legal_descriptors"]
    if "toc_legal_evidence" not in st.session_state:
        try:
            evidence=[]
            with st.spinner("Structuring national legislation…" if en else "Po strukturohen aktet shqiptare…"):
                for i,(name,data,act,_) in enumerate(descriptors,1):
                    evidence.extend(national_evidence(name,data,act,i))
            st.session_state["toc_legal_evidence"]=evidence
        except (ValueError,AssertionError) as exc:
            # Safe diagnostics: no raw exception, file contents or credentials.
            reason=str(exc)
            if "Ambiguous repeated letter point" in reason:
                detail="Numërtimi i shkronjave përsëritet brenda një pike."
            elif "Too many legal units" in reason:
                detail="Numri i njësive tejkalon kufirin teknik të parser-it."
            elif "character limit" in reason:
                detail="Teksti tejkalon kufirin e karaktereve."
            elif "referenca të përsëritura" in reason:
                detail="Referencat e dispozitave nuk janë unike."
            elif "contiguous" in reason or "Segmentation" in reason or "omitted source" in reason:
                detail="Kontrolli i ruajtjes së tekstit burimor nuk kaloi."
            elif "figura" in reason or "tabela komplekse" in reason or "numërtim automatik" in reason:
                detail="Elementet grafike, tabelat ose numërtimi automatik kërkojnë verifikim manual."
            elif "kontrollin e dokumentit publik" in reason:
                detail="Kontrolli i dokumentit publik nuk kaloi."
            else:
                detail="Strukturimi i dispozitave nuk përfundoi."
            st.error(f"Akti kombëtar {i}: {detail}")
            st.session_state["toc_legal_running"]=False
            if st.button("Provo përsëri",key="toc_retry_import"):
                st.session_state["toc_legal_authorized"]=False
                st.session_state.pop("toc_legal_descriptors",None)
                st.session_state.pop("toc_legal_metadata",None)
                st.rerun()
            return
    evidence=st.session_state["toc_legal_evidence"]
    findings=st.session_state["toc_legal_results"]
    pending=[u for u in prepared.units if u.reference not in findings]
    st.caption(f"{len(evidence)} national provisions identified." if en else f"{len(evidence)} njësi kombëtare të identifikuara.")
    st.progress(len(findings)/len(prepared.units),text=(f"Processed {len(findings)} / {len(prepared.units)} EU provisions" if en else f"Përpunuar {len(findings)} / {len(prepared.units)} njësi të BE-së"))
    if st.session_state.get("toc_article_map") is not None:
        st.caption(f"{len(st.session_state['toc_article_map'].groups)} grupe nenesh të indeksuara lokalisht; pa thirrje API për indeksimin.")
    retrieval=st.session_state.get("toc_retrieval_index")
    if retrieval is not None and retrieval.mode=="fallback":
        st.caption("Semantic search unavailable; using local legal search."
                   if en else "Kërkimi semantik nuk është i disponueshëm; po përdoret kërkimi juridik lokal.")
    elif retrieval is not None and retrieval.mode=="mixed":
        st.caption("Long provisions also use local legal search."
                   if en else "Për dispozitat e gjata përdoret edhe kërkimi juridik lokal.")
    if not st.session_state["toc_legal_running"]:
        technical=[ref for ref,f in findings.items() if not f.status and
                   st.session_state.get("toc_decision_audits",{}).get(ref,{}).get("technical_retry")]
        if technical:
            st.caption((f"{len(technical)} rows failed technical validation; successful classifications are retained." if en else
                        f"{len(technical)} rreshta nuk kaluan kontrollin teknik; klasifikimet e vlefshme ruhen."))
            stage_labels={"extraction":"nxjerrja e kërkesave","screening":"shqyrtimi i evidencës","assessment":"vlerësimi","review":"kontrolli juridik"}
            with st.expander("Technical diagnostics" if en else "Diagnostika teknike"):
                for ref in technical[:20]:
                    a=st.session_state.get("toc_decision_audits",{}).get(ref,{})
                    stage=a.get("validation_stage","")
                    detail=a.get("validation_error","response validation failed")
                    st.text(f"{ref}: {stage if en else stage_labels.get(stage,stage)} — {detail}")
            if st.button("Retry technical failures" if en else "Riprovo rreshtat me gabime teknike",key="toc_retry_technical"):
                for ref in technical:
                    findings.pop(ref,None)
                    st.session_state.get("toc_decision_audits",{}).pop(ref,None)
                    st.session_state.get("toc_assessed_rows",{}).pop(ref,None)
                st.session_state["toc_legal_running"]=True
                st.session_state["toc_legal_error"]=False
                st.session_state.pop("toc_ai_last_error",None)
                st.rerun()
    if pending and not st.session_state["toc_legal_running"]:
        router=session_transport(st.session_state,st.secrets)
        stats=router.snapshot()
        if stats.get("gemini_retry_after",0)>0:
            st.caption(("Gemini cooldown: " if en else "Gemini: kufizim aktiv; intervali i riprovimit (sekonda): ")+str(stats["gemini_retry_after"]))
        if st.session_state["toc_legal_error"]:
            st.error(st.session_state.get("toc_ai_last_error") or ("Analysis or translation was interrupted. Completed results are retained; you can resume." if en else "Analiza ose përkthimi u ndërpre. Rezultatet ekzistuese ruhen; mund të vazhdosh."))
        if st.button(create_label if not findings else ("Resume analysis" if en else "Vazhdo analizën"),
                     key="toc_start_analysis",type="primary"):
            st.session_state["toc_legal_running"]=True
            st.session_state["toc_legal_error"]=False
            st.rerun()
    if pending and st.session_state["toc_legal_running"]:
        try:
            metrics=st.session_state.get("toc_request_metrics")
            if metrics is None:
                metrics=RequestMetrics(post=session_transport(st.session_state,st.secrets))
                st.session_state["toc_request_metrics"]=metrics
            audits=st.session_state.setdefault("toc_decision_audits",{})
            account=st.secrets.get("CLOUDFLARE_ACCOUNT_ID","")
            token=st.secrets.get("CLOUDFLARE_API_TOKEN","")
            if "toc_national_languages" not in st.session_state:
                st.session_state["toc_national_languages"]=evidence_languages(evidence)
            languages=st.session_state["toc_national_languages"]
            label_cache=st.session_state.setdefault("toc_national_labels",{})
            display_cache=st.session_state.setdefault("toc_national_display",{})
            labels={(e.act,e.source):act_identity(e.act)[0] for e in evidence}
            translate_labels(labels,label_cache,languages,target=output_language,account=account,token=token,post=metrics)
            if "toc_retrieval_index" not in st.session_state:
                with st.spinner("Indexing legal provisions…" if en else "Po indeksohen dispozitat juridike…"):
                    index=LegalIndex(evidence)
                st.session_state["toc_retrieval_index"]=index
            index=st.session_state["toc_retrieval_index"]
            if "toc_prepared_corpus" not in st.session_state:
                st.session_state["toc_prepared_corpus"]=PreparedCorpus(evidence)
                st.session_state["toc_eu_tree"]=LegalTree(prepared.units)
            corpus=st.session_state["toc_prepared_corpus"]
            tree=st.session_state["toc_eu_tree"]
            if "toc_article_map" not in st.session_state:
                st.session_state["toc_article_map"]=ArticleMap(prepared.units,evidence,translations,index=index,corpus=corpus)
            article_map=st.session_state["toc_article_map"]
            checkpoints=st.session_state.setdefault("toc_row_checkpoints",{})
            assessed=st.session_state.setdefault("toc_assessed_rows",{})
            batch=pending[:1]
            jobs=[]
            for u in batch:
                if u.reference not in assessed:
                    context,context_complete=tree.context(u)
                    cache=checkpoints.setdefault(u.reference,{})
                    audit=audits.setdefault(u.reference,{})
                    audit.pop("technical_retry",None)
                    jobs.append((u.reference,(u,context,context_complete,cache,audit,
                                              (translations or {}).get(u.reference,""))))
            # Workers only receive plain immutable inputs and their own
            # checkpoint dictionary. Streamlit state remains on the main thread.
            def analyse_job(job):
                u,context,context_complete,cache,audit,translated=job
                return analyse_unit_structured(u,translated,
                    evidence,account=account,token=token,scope=scope,
                    corpus_confirmed=confirmed,language=output_language,eu_context=context,
                    retrieval_index=index,eu_act=prepared.title,context_complete=context_complete,
                    prepared_corpus=corpus,stage_cache=cache,audit=audit,post=metrics,
                    article_map=article_map,exhaustive=exhaustive)
            failed=False
            for result in run_batch(jobs,analyse_job,max_workers=1):
                if result.error is not None:
                    failed=True
                    st.session_state["toc_ai_last_error"]=service_message(result.error,output_language)
                else:
                    assessed[result.key]=result.value
                    if not audits.get(result.key,{}).get("technical_retry"):
                        checkpoints.pop(result.key,None)
            # Translate on the main thread to share the evidence cache safely.
            # Preserve all successful assessments, even if another row failed.
            for u in batch:
                if u.reference not in assessed:
                    continue
                finding=assessed[u.reference]
                try:
                    translate_selected(evidence,finding.ids,display_cache,languages,
                        target=output_language,account=account,token=token,trees=corpus.trees,post=metrics)
                except Exception as exc:
                    failed=True
                    st.session_state["toc_ai_last_error"]=service_message(exc,output_language)
                    continue
                findings[u.reference]=finding
                assessed.pop(u.reference,None)
            recent=[u.reference for u in prepared.units if u.reference in findings][-2:]
            if len(recent)==2 and all(audits.get(ref,{}).get("technical_retry") for ref in recent):
                failed=True
                st.session_state["toc_ai_last_error"]=("Two consecutive technical failures. Check diagnostics before retrying." if en else "Dy rreshta radhazi nuk kaluan kontrollin teknik. Kontrollo diagnostikën përpara riprovimit.")
            if failed:
                st.session_state["toc_legal_running"]=False
                st.session_state["toc_legal_error"]=True
        except Exception as exc:
            st.session_state["toc_ai_last_error"]=service_message(exc,output_language)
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
            word=export_analysis(blank_word,prepared.units,findings,evidence,scope=scope,language=output_language,
                display_texts=st.session_state.get("toc_national_display",{}),
                display_labels=st.session_state.get("toc_national_labels",{}),
                source_languages=st.session_state.get("toc_national_languages",{}),strict_validation=True,preserve_existing=preserve_existing,targeted_analysis=not exhaustive)
        except (ValueError,AssertionError):
            st.error("Eksporti u bllokua nga kontrolli i integritetit.")
            return
        st.download_button(("Download partial draft" if pending else "Download Full ToC (.docx)") if en else ("Shkarko draftin e pjesshëm" if pending else "Shkarko Full ToC (.docx)"),data=word,
            file_name="ALBA_Partial_ToC_Draft.docx" if pending else "ALBA_Full_ToC_Draft.docx",mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            key="toc_full_download")

        if not pending and exhaustive:
            from toc_drafting_ui import render_drafting
            render_drafting(prepared,findings,evidence,st.session_state.get("toc_decision_audits",{}),
                scope=scope,confirmed=confirmed,language=output_language,analysis_key=key)
