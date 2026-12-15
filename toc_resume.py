"""Portable, source-bound checkpoints for preliminary ToC analysis.

No credentials, uploads, pickle, server-wide user storage or legal audit claims.
Browser checkpoints are untrusted input and must be checked against reuploads.
"""
import hashlib
import json
from io import BytesIO
from docx import Document
from toc_analysis import Finding,act_identity,display_reference
from toc_existing import operative_row_indices
from toc_bilingual import evidence_languages,validate_display_text,label_language,extra_issues
from toc_quality import critical_translation_issues
from toc_validator import require_findings
from privacy_guard import scan_text_fields

SCHEMA=1
MAX_BYTES=3_500_000

def _digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(",",":")).encode()).hexdigest()

def project_identity(units,evidence,scope,language,confirmed,*,title=""):
    return _digest([SCHEMA,title,scope,language,bool(confirmed),
        [[u.reference,u.text] for u in units],
        [[e.id,e.act,e.reference,e.text,e.source] for e in evidence]])

def _catalogue(evidence):
    return list(dict.fromkeys((e.act,e.source) for e in evidence))

def pack_project(identity,findings,evidence,display,labels,languages,language):
    # Only classified rows are reusable. Unresolved and failed rows may
    # be retried on a new session, never counted as completed classifications.
    rows={r:{"ids":list(f.ids),"status":f.status,"comment":f.comment}
          for r,f in findings.items() if f.status and not f.requirements}
    used={eid for f in rows.values() for eid in f["ids"]}
    texts={e.id:display[e.id] for e in evidence if e.id in used and e.id in display
           and languages[(e.act,e.source)]!=language}
    titles={str(i):labels[k] for i,k in enumerate(_catalogue(evidence),1)
            if k in labels and label_language(act_identity(k[0])[0],languages[k])!=language}
    value={"schema":SCHEMA,"identity":identity,"rows":rows,"texts":texts,"titles":titles}
    raw=json.dumps(value,ensure_ascii=False,separators=(",",":"))
    if len(raw.encode())>MAX_BYTES:
        raise ValueError("Project checkpoint exceeds storage limit.")
    return raw

def restore_project(raw,identity,units,evidence,language):
    if not isinstance(raw,str) or len(raw.encode())>MAX_BYTES:
        raise ValueError("Invalid project checkpoint.")
    value=json.loads(raw)
    if (not isinstance(value,dict) or set(value)!={"schema","identity","rows","texts","titles"}
        or value["schema"]!=SCHEMA or value["identity"]!=identity
        or any(not isinstance(value[k],dict) for k in ("rows","texts","titles"))):
        raise ValueError("Checkpoint does not match the uploaded sources and options.")
    rows=value["rows"]
    if len(rows)>len(units):
        raise ValueError("Invalid checkpoint row count.")
    findings={}
    for ref,row in rows.items():
        if (not isinstance(row,dict) or set(row)!={"ids","status","comment"} or
            not isinstance(row["ids"],list) or any(not isinstance(x,str) for x in row["ids"]) or
            not isinstance(row["status"],str) or row["status"] not in {"F","P","N","N/A"} or
            not isinstance(row["comment"],str) or len(row["comment"])>600 or
            (row["status"]=="N" and row["ids"])):
            raise ValueError("Invalid checkpoint classification.")
        if scan_text_fields(row["comment"],public_legal=True).blocked:
            raise ValueError("Invalid checkpoint comment.")
        findings[ref]=Finding(tuple(row["ids"]),row["status"],row["comment"])
    require_findings(units,findings,evidence,language=language)
    langs=evidence_languages(evidence)
    catalogue=_catalogue(evidence)
    by_id={e.id:e for e in evidence}
    display={};labels={}
    used={eid for f in findings.values() for eid in f.ids}
    if not set(value["texts"]).issubset(used) or not set(value["titles"]).issubset({str(i) for i in range(1,len(catalogue)+1)}):
        raise ValueError("Unknown checkpoint display reference.")
    for eid in used:
        e=by_id[eid];lang=langs[(e.act,e.source)]
        text=e.text if lang==language else value["texts"].get(eid)
        if not isinstance(text,str) or len(text)>100000 or not text.strip():
            raise ValueError("Missing checkpoint translation.")
        validate_display_text(e,text,lang,language)
        if scan_text_fields(text,public_legal=True).blocked:
            raise ValueError("Invalid checkpoint text.")
        display[eid]=text
    for i,key in enumerate(catalogue,1):
        full=act_identity(key[0])[0]
        if label_language(full,langs[key])==language:
            labels[key]=full
        elif str(i) in value["titles"]:
            label=value["titles"][str(i)]
            if (not isinstance(label,str) or len(label)>4000 or not label.strip()
                or critical_translation_issues(full,label,target_language=language)
                or extra_issues(full,label) or scan_text_fields(label,public_legal=True).blocked):
                raise ValueError("Invalid checkpoint title.")
            labels[key]=label
    return findings,display,labels

def resume_word(data,units,evidence,scope,language):
    """Reuse classified rows only when national references AND exact texts match.

    Word has no trustworthy review audit. Results remain preliminary. Same-
    language source cells can be matched exactly; translated evidence without
    a checkpoint is reanalysed rather than silently trusting an old translation.
    """
    table=Document(BytesIO(data)).tables[0]
    catalogue=_catalogue(evidence)
    header=table.rows[0].cells[2].text.splitlines()
    groups={f"1.{i}":k for i,k in enumerate(catalogue,1)}
    names={}
    import re
    for line in header:
        match=re.match(r"^(1\.\d+)\.\s+(.+)$",line.strip())
        if match:
            if match[1] in names:
                raise ValueError("Duplicate national act code in Word.")
            names[match[1]]=match[2]
    scope_en={"Legjislacioni në fuqi":"Legislation in force (as supplied)",
        "Projektakt":"Draft legislation","Kuadri i propozuar pas integrimit të ndryshimeve":"Proposed consolidated framework"}
    scope_name=scope if language=="sq" else scope_en.get(scope,scope)
    # Require an ALBA-style scope and exact act catalogue, not a title substring.
    expected={}
    for code,key in groups.items():
        full=act_identity(key[0])[0]
        if key[0].endswith("[Projektakt]"):
            full+=" (draft)" if language=="en" else " (projektakt)"
        elif key[0].endswith("[Tekst i integruar i propozuar]"):
            full+=" (proposed consolidated text)" if language=="en" else " (tekst i integruar i propozuar)"
        expected[code]=full
    if names!=expected or not any(line.startswith(scope_name+" · ") for line in header):
        return {},{},sum(bool(table.rows[i].cells[5].text.strip()) for i in operative_row_indices(table))
    by_ref={}
    for code,key in groups.items():
        for e in evidence:
            if (e.act,e.source)==key:
                ref=display_reference(e.reference,language)
                by_ref.setdefault((code,ref),[]).append(e)
    positions=operative_row_indices(table)
    if len(positions)!=len(units):
        raise ValueError("Word source row mismatch.")
    findings={};display={};skipped=0
    for pos,unit in zip(positions,units):
        cells=table.rows[pos].cells
        if cells[0].text!=unit.reference or cells[1].text!=unit.text:
            raise ValueError("Word EU source mismatch.")
        status=cells[5].text.strip();comment=cells[6].text.strip()
        if not status:
            continue
        ids=[];selected=[];texts=[]
        try:
            if status not in {"F","P","N","N/A"} or len(comment)>600:
                raise ValueError("Invalid saved classification.")
            codes=cells[2].text.split("\n\n");refs=cells[3].text.split("\n\n")
            if status in {"N","N/A"} and all(cells[j].text.strip() in {"","—","–","-"} for j in (2,3,4)):
                pass
            else:
                if len(codes)!=len(refs) or len(set(codes))!=len(codes):
                    raise ValueError("Invalid saved references.")
                for code,group in zip(codes,refs):
                    matched=[]
                    for ref in group.split("; "):
                        options=by_ref.get((code,ref),[])
                        if len(options)!=1:
                            raise ValueError("Unknown or ambiguous national reference.")
                        matched.append(options[0])
                    selected.extend(matched)
                    texts.append("\n\n".join(e.text for e in matched))
                if "\n\n".join(texts)!=cells[4].text:
                    raise ValueError("National source text changed or translated.")
                ids=[e.id for e in selected]
            if status=="N" and ids:
                raise ValueError("Invalid saved negative finding.")
            if scan_text_fields(comment,public_legal=True).blocked:
                raise ValueError("Invalid saved comment.")
            f=Finding(tuple(ids),status,comment)
            require_findings([unit],{unit.reference:f},evidence,language=language)
            findings[unit.reference]=f
            display.update({e.id:e.text for e in selected})
        except ValueError:
            skipped+=1
    return findings,display,skipped
