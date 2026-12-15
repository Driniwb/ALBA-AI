"""Offline, explicit-crosswalk benchmark for expert and generated ToCs.

Usage:
 python toc_benchmark.py inventory reference.docx
 python toc_benchmark.py compare reference.docx generated.docx crosswalk.json

No network, no legal classification by this module, no automatic fuzzy matching.
A reviewed crosswalk binds exact document hashes, equivalent scope and row pairs.
Unmatched expert rows are counted as unassessed, never silently discarded.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from collections import Counter
from docx import Document
from io import BytesIO

STATUSES={"F","P","N","N/A"}
def status(text):
    v=" ".join(text.upper().split())
    if v in STATUSES:return v
    if v in {"NUK APLIKOHET (N/A)","NOT APPLICABLE (N/A)"}:return "N/A"
    return ""

def inventory(file):
    data=Path(file).read_bytes()
    doc=Document(BytesIO(data))
    tables=[t for t in doc.tables if len(t.columns)==7 and len(t.rows)>=4]
    if len(tables)!=1:raise ValueError("Exactly one seven-column ToC is required.")
    table=tables[0]
    if [c.text.strip() for c in table.rows[1].cells]!=list("1234567"):
        raise ValueError("Unexpected ToC column header.")
    rows=[]
    for i,row in enumerate(table.rows[3:],1):
        c=[cell.text.strip() for cell in row.cells]
        rows.append({"row":i,"reference":c[0],"eu_text":c[1],"act_codes":c[2],
                     "national_reference":c[3],"national_text":c[4],
                     "status":status(c[5]),"raw_status":c[5],"comment":c[6]})
    return {"sha256":hashlib.sha256(data).hexdigest(),
            "eu_title":table.rows[0].cells[0].text,
            "national_header":table.rows[0].cells[2].text,
            "rows":rows}

def pct(n,d):return round(100*n/d,2) if d else None

def compare(reference,generated,crosswalk):
    """One-to-one scored rows only; split/merge rows require expert resolution.

    Explicit reviewed mapping keys: expert row, generated row. The reviewer
    records canonical national evidence keys as strings (act identity +
    version + exact provision locator) for both rows; no inference from
    numeric act codes or flattened reference text.
    """
    if crosswalk.get("reference_sha256")!=reference["sha256"] or crosswalk.get("generated_sha256")!=generated["sha256"]:
        raise ValueError("Crosswalk is not bound to these exact documents.")
    if crosswalk.get("same_legal_scope_and_versions_confirmed") is not True:
        raise ValueError("Matching legal scope and source versions must be confirmed.")
    if crosswalk.get("row_pairs_reviewed") is not True:
        raise ValueError("Crosswalk row pairs must be reviewed against the EU text.")
    a={r["row"]:r for r in reference["rows"]}
    b={r["row"]:r for r in generated["rows"]}
    matched=set();used=set();correct=0;classified=0
    tp=fp=fn=0;mapping_rows=0
    matrix=Counter();differences=[]
    eligible={i for i,r in a.items() if r["status"] in STATUSES}
    for pair in crosswalk["pairs"]:
        x,y=pair["expert_row"],pair["generated_row"]
        if type(x) is not int or type(y) is not int or x not in eligible or y not in b or x in matched or y in used:
            raise ValueError("Invalid, repeated or unclassified benchmark pair.")
        matched.add(x);used.add(y)
        e,g=a[x],b[y]
        es,gs=e["status"],g["status"]
        matrix[(es,gs or "UNCLASSIFIED")]+=1
        correct+=int(es==gs)
        classified+=int(gs in STATUSES)
        if es!=gs:differences.append({"expert_row":x,"generated_row":y,"expected":es,"actual":gs or "UNCLASSIFIED"})
        if "expert_evidence" in pair or "generated_evidence" in pair:
            def keys(field):
                val=pair.get(field)
                if not isinstance(val,list) or any(not isinstance(k,str) or not k.strip() for k in val) or len(set(val))!=len(val):
                    raise ValueError("Both reviewed evidence-key lists are required.")
                return set(val)
            ek,gk=keys("expert_evidence"),keys("generated_evidence")
            tp+=len(ek&gk);fp+=len(gk-ek);fn+=len(ek-gk);mapping_rows+=1
    for x in sorted(eligible-matched):
        matrix[(a[x]["status"],"UNMATCHED")]+=1
    return {"expert_rows":len(a),"expert_classified_rows":len(eligible),
            "generated_rows":len(b),"matched_rows":len(matched),
            "unmatched_expert_rows":sorted(eligible-matched),
            "unmatched_generated_rows":sorted(set(b)-used),
            "row_match_coverage_pct":pct(len(matched),len(eligible)),
            "classification_coverage_pct":pct(classified,len(eligible)),
            "classification_agreement_matched_pct":pct(correct,len(matched)),
            "classification_agreement_all_expert_rows_pct":pct(correct,len(eligible)),
            "evidence_reviewed_rows":mapping_rows,"evidence_true_positive":tp,
            "evidence_extra":fp,"evidence_missing":fn,
            "evidence_precision_pct":pct(tp,tp+fp),"evidence_recall_pct":pct(tp,tp+fn),
            "confusion":[{"expected":x,"actual":y,"count":n} for (x,y),n in sorted(matrix.items())],
            "status_differences":differences,
            "limitations":"Agreement with the supplied expert reference, not independent legal correctness. Evidence metrics cover reviewed evidence pairs only. Unmatched rows require manual alignment; no automatic split/merge scoring."}

def suggest_crosswalk(reference,generated):
    """Suggest unique exact-text matches only; never approve legal scope.

    Duplicate text, differing language, and split/merge cases remain for review.
    No similarity-based match is silently scored.
    """
    def normalise(value):
        return " ".join(value.split())
    def index(rows):
        result={}
        for r in rows:
            key=normalise(r.get("eu_text",""))
            if key: result.setdefault(key,[]).append(r["row"])
        return result
    a=index(reference["rows"]);b=index(generated["rows"])
    pairs=[{"expert_row":a[k][0],"generated_row":b[k][0]} for k in a
           if len(a[k])==1 and len(b.get(k,[]))==1]
    return {"reference_sha256":reference["sha256"],"generated_sha256":generated["sha256"],
            "same_legal_scope_and_versions_confirmed":False,"row_pairs_reviewed":False,
            "pairs":sorted(pairs,key=lambda p:p["expert_row"]),
            "unmatched_expert_rows":[r["row"] for r in reference["rows"] if r["row"] not in {p["expert_row"] for p in pairs}],
            "unmatched_generated_rows":[r["row"] for r in generated["rows"] if r["row"] not in {p["generated_row"] for p in pairs}]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    inv=sub.add_parser("inventory");inv.add_argument("file")
    suggest=sub.add_parser("suggest");suggest.add_argument("reference");suggest.add_argument("generated")
    comp=sub.add_parser("compare");comp.add_argument("reference");comp.add_argument("generated");comp.add_argument("crosswalk")
    args=p.parse_args()
    if args.command=="inventory":result=inventory(args.file)
    elif args.command=="suggest":result=suggest_crosswalk(inventory(args.reference),inventory(args.generated))
    else:result=compare(inventory(args.reference),inventory(args.generated),json.loads(Path(args.crosswalk).read_text(encoding="utf-8")))
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=="__main__":main()
