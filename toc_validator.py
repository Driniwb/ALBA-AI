"""Phase 5: fail-closed production ToC integrity validation.

Checks inspect actual Word cells and source-bound assessment records.
They are not a substitute for an expert legal review.
"""
from io import BytesIO
from collections import Counter
import hashlib
from docx.oxml.ns import qn
from docx import Document
from toc_legal_rules import derive_decision

VALID={"","F","P","N","N/A"}

def require_findings(units,findings,evidence,*,language,strict=False):
    refs=[u.reference for u in units]
    ids=[e.id for e in evidence]
    if len(set(refs))!=len(refs) or len(set(ids))!=len(ids):
        raise ValueError("Duplicate source references or evidence IDs.")
    if not set(findings).issubset(refs):
        raise ValueError("Finding refers to an unknown EU provision.")
    by_id={e.id:e for e in evidence}
    by_ref={u.reference:u for u in units}
    for ref,f in findings.items():
        if f.status not in VALID or len(set(f.ids))!=len(f.ids) or not set(f.ids).issubset(by_id):
            raise ValueError("Invalid legal finding or national evidence reference.")
        if f.status in {"F","P"} and not f.ids:
            raise ValueError("Positive alignment lacks national evidence.")
        if f.status in {"P","N","N/A"} and f.comment.strip() in {"","-","—","–"}:
            raise ValueError("Legal classification lacks a concrete explanation.")
        if not strict:
            continue
        if f.status and not f.requirements:
            raise ValueError("Conclusive status lacks a requirement-level audit.")
        if f.requirements:
            seen=set();used=set()
            for a in f.requirements:
                r=a.requirement
                if r.id in seen or not r.anchor.strip() or r.anchor not in by_ref[ref].text:
                    raise ValueError("Invalid or duplicate EU requirement anchor.")
                seen.add(r.id)
                for eid,quote in a.evidence:
                    if eid not in by_id or not quote.strip() or quote not in by_id[eid].text:
                        raise ValueError("National quotation is not in the source evidence.")
                    used.add(eid)
            if used!=set(f.ids):
                raise ValueError("Displayed evidence does not match the requirement audit.")
            if f.status:
                derived=derive_decision(f.requirements,complete=True,language=language)
                if derived.status!=f.status or set(derived.ids)!=set(f.ids):
                    raise ValueError("Row status does not match the audited legal outcomes.")

def picture_fingerprints(cell):
    """Compare actual embedded image bytes in drawing order, not relationship IDs."""
    fingerprints=[]
    for drawing in cell._tc.xpath(".//w:drawing"):
        images=[]
        for blip in drawing.xpath(".//a:blip"):
            rid=blip.get(qn("r:embed"))
            if not rid or rid not in cell.part.related_parts:
                raise ValueError("A technical figure is not embedded.")
            images.append(hashlib.sha256(cell.part.related_parts[rid].blob).hexdigest())
        fingerprints.append(tuple(images))
    return fingerprints

def require_word_integrity(word,blank_word,units,expected,display_ref,*,row_indices=None):
    """Check every data cell plus original EU inline picture count."""
    doc=Document(BytesIO(word))
    base=Document(BytesIO(blank_word))
    if len(doc.tables)!=len(base.tables) or not doc.tables:
        raise ValueError("Unexpected ToC table count.")
    t=doc.tables[0];b=base.tables[0]
    indices=list(range(3,len(t.rows))) if row_indices is None else list(row_indices)
    if len(t.columns)!=7 or len(indices)!=len(units) or len(b.rows)!=len(t.rows) or indices!=sorted(set(indices)) or any(i<3 or i>=len(t.rows) for i in indices):
        raise ValueError("Unexpected ToC table dimensions.")
    if len(expected)!=len(units):
        raise ValueError("Incomplete export expectation.")
    for k,(i,u) in enumerate(zip(indices,units)):
        row=t.rows[i]
        if len(row.cells)!=7 or row.cells[0].text!=display_ref(u.reference):
            raise AssertionError("EU reference changed during export.")
        if row.cells[1].text!=b.rows[i].cells[1].text:
            raise AssertionError("EU display text changed during Full ToC export.")
        if picture_fingerprints(row.cells[1])!=picture_fingerprints(b.rows[i].cells[1]):
            raise AssertionError("EU technical figures changed during export.")
        if [row.cells[j].text for j in range(2,7)]!=expected[k]:
            raise AssertionError("National text, reference or classification changed during export.")

def validation_summary(units,findings):
    counts=Counter(f.status for f in findings.values())
    return {"source_units":len(units),"analysed":len(findings),
            "pending":len(units)-len(findings),"unresolved":counts[""],
            "classified":sum(counts[s] for s in ("F","P","N","N/A")),
            "statuses":{s:counts[s] for s in ("F","P","N","N/A")}}
