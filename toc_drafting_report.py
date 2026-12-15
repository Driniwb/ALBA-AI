"""Phase 7 separate editable legislative working report, in Albanian."""
from io import BytesIO
from collections import Counter
from docx import Document
from docx.shared import Cm,Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from toc_analysis import act_identity
from toc_legislative_drafting import overlapping_targets

MODES={"replace":"Zëvendësim i tekstit","insert_after":"Shtesë pas tekstit të identifikuar",
       "new_instrument":"Dispozitë për një akt të veçantë (për shqyrtim)",
       "manual_review":"Shqyrtim juridik paraprak"}
OUTCOMES={"addresses":"Mangësia duket e adresuar në skenarin hipotetik",
          "partial":"Mangësia adresohet pjesërisht",
          "unresolved":"Kërkon verifikim juridik"}

def export_drafting_report(eu_title,scope,gaps,results,evidence,findings):
    doc=Document()
    s=doc.sections[0];s.top_margin=Cm(2);s.bottom_margin=Cm(2)
    s.left_margin=Cm(2.2);s.right_margin=Cm(2.2)
    normal=doc.styles["Normal"];normal.font.name="Arial";normal.font.size=Pt(10)
    doc.add_heading("Analiza e mangësive dhe propozimet për përafrim",0)
    doc.add_paragraph(eu_title)
    doc.add_paragraph("Objekti i analizës: "+scope)
    by_id={e.id:e for e in evidence}
    codes={k:f"1.{i}" for i,k in enumerate(dict.fromkeys((e.act,e.source) for e in evidence),1)}
    statuses=Counter(f.status for f in findings.values())
    doc.add_paragraph(f"ToC bazë: F {statuses['F']}; P {statuses['P']}; N {statuses['N']}; N/A {statuses['N/A']}; pa klasifikim {statuses['']}.")
    doc.add_paragraph("Dokument pune. Propozimet mbështeten në analizën paraprake të akteve të ngarkuara dhe nuk përbëjnë ndryshime të miratuara. Klasifikimi i ToC-së bazë mbetet i pandryshuar. Rivlerësimi hipotetik nuk përbën një ToC të re të verifikuar.")
    proposals={};reviews={}
    for ref,(ps,rs) in results.items():
        for p in ps:proposals[p.gap_id]=p
        for r in rs:reviews[r.gap_id]=r
    conflicts=overlapping_targets(list(proposals.values()))
    doc.add_paragraph(f"Kërkesa me mangësi: {len(gaps)}; të trajtuara në draft: {len(proposals)}; në pritje: {len(gaps)-len(proposals)}.")
    if not gaps:
        doc.add_paragraph("Nuk janë identifikuar kërkesa të klasifikuara P/N të përshtatshme për hartim. Kjo nuk dëshmon përafrim të plotë.")
    def field(label,text):
        p=doc.add_paragraph()
        p.add_run(label+": ").bold=True
        p.add_run(text)
    for g in gaps:
        doc.add_heading(f"{g.id} — {g.eu_reference}",level=2)
        field("Kërkesa e BE-së (tekst burimor)",g.anchor)
        field("Mangësia (nga analiza bazë)",g.reason)
        if g.evidence_ids:
            field("Referencat kombëtare", "; ".join(codes[(by_id[i].act,by_id[i].source)]+" — "+by_id[i].reference for i in g.evidence_ids))
        p=proposals.get(g.id)
        if p is None:
            doc.add_paragraph("Propozimi ende nuk është hartuar.")
            continue
        field("Lloji i masës",MODES[p.mode])
        if p.target_id:
            e=by_id[p.target_id]
            field("Akti dhe dispozita",codes[(e.act,e.source)]+" — "+act_identity(e.act)[0]+" — "+e.reference)
            field("Teksti ekzistues / pika e referimit (burimi)",p.original)
        if p.proposed_text:
            field("Teksti i propozuar",p.proposed_text)
        field("Arsyetimi",p.rationale)
        field("Kushtet dhe varësitë",p.dependencies)
        r=reviews[g.id]
        field("Vlerësimi hipotetik",OUTCOMES["unresolved" if g.id in conflicts else r.outcome])
        field("Kontrolli juridik",r.reason)
        field("Çështje për verifikim",r.risks)
        if g.id in conflicts:
            doc.add_paragraph("Kujdes: disa propozime prekin të njëjtën dispozitë. Duhet harmonizim i përbashkët përpara integrimit.")
    unresolved=[ref for ref,f in findings.items() if not f.status]
    if unresolved:
        doc.add_heading("Dispozitat pa klasifikim",level=1)
        for ref in unresolved:
            field(ref,findings[ref].comment or "Kërkon verifikim juridik.")
    doc.add_heading("Hapi pasues",level=1)
    doc.add_paragraph("Verifikoni kompetencën, bazën ligjore, koherencën dhe ndërveprimin e ndryshimeve. Pas shqyrtimit nga eksperti, integroni ndryshimet në një kopje të veçantë të akteve dhe ngarkoni kuadrin e propozuar për një analizë të re të plotë. Mos zëvendësoni automatikisht aktet burimore.")
    doc.add_heading("Aktet kombëtare të përdorura",level=1)
    for (act,source),code in codes.items():
        doc.add_paragraph(code+". "+act+" — "+source)
    out=BytesIO();doc.save(out)
    return out.getvalue()
