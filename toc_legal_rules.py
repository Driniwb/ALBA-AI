"""Phase 2: evidence-bound legal decision rules.

The model identifies and evaluates requirements; Python derives the row status.
Exact source anchors are mandatory. This is a preliminary legal assessment,
not a proof that a model has identified every legal obligation.
"""
from __future__ import annotations
from dataclasses import dataclass, replace

class DecisionValidationError(ValueError):
    pass

MAX_REQUIREMENTS=24
MAX_REASON=600
KINDS={"obligation","right","definition","scope","procedure","power","option",
       "exception","technical","transitional","institutional","other"}
OUTCOMES={"covered","partial","absent","not_applicable","unresolved"}
NA_BASES={"eu_only","objective_scope","optional_not_exercised","expired_no_effect"}
TIMINGS={"pre_accession","from_accession","membership_only","not_relevant","uncertain"}

@dataclass(frozen=True)
class Requirement:
    id: str
    anchor: str
    kind: str
    description: str

@dataclass(frozen=True)
class Assessment:
    requirement: Requirement
    outcome: str
    evidence: tuple[tuple[str,str], ...]
    timing: str
    na_basis: str
    reason: str

@dataclass(frozen=True)
class Decision:
    ids: tuple[str,...]
    status: str
    comment: str
    assessments: tuple[Assessment,...]

def _fail(message):
    raise DecisionValidationError(message)

def _string(value,limit,required=True):
    if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):
        _fail("Invalid decision text")
    return value

def _quote(value,source):
    # Preserve the exact contiguous source substring. Models sometimes turn
    # PDF/Word line wrapping into spaces. Recover ONLY a unique whitespace-
    # equivalent match; never repair spelling, punctuation or omitted words.
    if not isinstance(value,str) or not value.strip():
        _fail("Quote is not present in the supplied source")
    if value in source:
        return value
    import re
    words=value.strip().split()
    if len(words)>1 and len(value)<=16000:
        pattern=r"\s+".join(re.escape(w) for w in words)
        matches=list(re.finditer(pattern,source))
        if len(matches)==1:
            return matches[0].group()
    _fail("Quote is not present in the supplied source")

def parse_requirements(payload,source,*,allow_source_id=False):
    if not isinstance(payload,dict) or set(payload)!={"requirements"}:
        _fail("Invalid requirement extraction schema")
    rows=payload["requirements"]
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_REQUIREMENTS:
        _fail("Invalid number of requirements")
    result=[]
    seen=set()
    for i,row in enumerate(rows,1):
        if not isinstance(row,dict):
            _fail("Invalid requirement fields")
        if allow_source_id and set(row)=={"source_id","kind","description"}:
            # EU1 identifies the exact current source unit, not its parent
            # article, an external text, or a paraphrase supplied by the AI.
            if row["source_id"]!="EU1" or not source.strip():
                _fail("Unknown EU source ID")
            anchor=source
        elif set(row)=={"anchor","kind","description"}:
            anchor=_quote(row["anchor"],source)
        else:
            _fail("Invalid requirement fields")
        kind=_string(row["kind"],40)
        desc=_string(row["description"],400)
        if kind not in KINDS or (anchor,kind,desc) in seen:
            _fail("Unknown or duplicate requirement")
        seen.add((anchor,kind,desc))
        result.append(Requirement(f"R{i}",anchor,kind,desc))
    return tuple(result)

def parse_assessments(payload,requirements,candidates,*,allow_gap,language="sq",allow_source_ids=False):
    if not isinstance(payload,dict) or set(payload)!={"assessments","complete","issue"}:
        _fail("Invalid legal assessment schema")
    rows=payload["assessments"]
    if type(payload["complete"]) is not bool:
        _fail("Invalid completeness flag")
    issue=_string(payload["issue"],MAX_REASON,False).strip()
    if not payload["complete"] and not issue:
        _fail("Incomplete assessment requires an explanation")
    if not isinstance(rows,list) or len(rows)!=len(requirements):
        _fail("Missing or duplicate requirement assessment")
    reqs={r.id:r for r in requirements}
    by_id={e.id:e for e in candidates}
    if len(by_id)!=len(candidates):
        _fail("Duplicate candidate IDs")
    result={}
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"id","outcome","evidence","timing","na_basis","reason"}:
            _fail("Invalid assessment fields")
        rid=_string(row["id"],12)
        if rid not in reqs or rid in result:
            _fail("Unknown or duplicate requirement ID")
        outcome=_string(row["outcome"],30)
        timing=_string(row["timing"],30)
        basis=_string(row["na_basis"],40,False)
        reason=_string(row["reason"],MAX_REASON).strip()
        if outcome not in OUTCOMES or timing not in TIMINGS:
            _fail("Unknown legal outcome or timing")
        hits=row["evidence"]
        if not isinstance(hits,list) or len(hits)>40:
            _fail("Invalid evidence list")
        citations=[];seen=set()
        for hit in hits:
            if not isinstance(hit,dict) or (set(hit)!={"id","quote"} and not
                    (allow_source_ids and set(hit)=={"id"})):
                _fail("Invalid evidence fields")
            eid=_string(hit["id"],80)
            if eid not in by_id or eid in seen:
                _fail("Unknown or duplicate evidence ID")
            # Production maps whole immutable national provision units. The
            # source ID is resolved locally, never by retyping national law.
            # Legacy literal quotations still must pass exact validation.
            quote=_quote(hit["quote"],by_id[eid].text) if "quote" in hit else by_id[eid].text
            if not quote.strip():
                _fail("Empty national evidence")
            citations.append((eid,quote));seen.add(eid)
        if outcome in {"covered","partial"} and not citations:
            _fail("Positive coverage requires national source evidence")
        if outcome=="not_applicable":
            if basis not in NA_BASES:
                _fail("N/A requires an objective legal basis")
            if basis=="optional_not_exercised" and (reqs[rid].kind!="option" or not citations):
                _fail("Non-exercise of an option must be supported by supplied evidence")
            if basis=="eu_only" and reqs[rid].kind!="institutional":
                _fail("EU-only exclusion must concern an institutional requirement")
            if timing in {"from_accession","membership_only","uncertain"}:
                _fail("Accession timing or uncertainty cannot establish N/A")
        elif basis:
            _fail("N/A basis must be empty for other outcomes")
        if timing=="uncertain" and outcome!="unresolved":
            outcome="unresolved"
            reason=("Afati ose momenti i zbatimit kërkon verifikim." if language=="sq" else "The timing of application requires verification.")
        # A shortlist or unconfirmed corpus cannot prove the absence of
        # alternative coverage. Do not turn missing documents into gaps.
        if outcome in {"partial","absent"} and not allow_gap:
            outcome="unresolved"
            reason=("Kërkohet verifikim i kuadrit kombëtar për të përcaktuar nëse kërkesa mbulohet plotësisht." if language=="sq" else "The national legal framework requires verification before determining whether the requirement is fully covered.")
        result[rid]=Assessment(reqs[rid],outcome,tuple(citations),timing,basis,reason)
    return tuple(result[r.id] for r in requirements),payload["complete"],issue

def _summary(reasons):
    # Preserve complete reasons rather than silently cutting a legal sentence.
    # The full requirement-level reasons remain in the internal audit trace.
    out=[]
    for reason in reasons:
        if reason and reason not in out and len(" ".join(out+[reason]))<=MAX_REASON:
            out.append(reason)
    return " ".join(out)

def derive_decision(assessments,*,complete,issue="",language="sq"):
    assessments=tuple(assessments)
    ids=tuple(dict.fromkeys(eid for a in assessments for eid,_ in a.evidence))
    outcomes={a.outcome for a in assessments}
    if not assessments or not complete or "unresolved" in outcomes:
        comment=issue or _summary(a.reason for a in assessments if a.outcome=="unresolved") or ("Kërkon verifikim juridik." if language=="sq" else "Legal verification required.")
        return Decision(ids,"",comment,assessments)
    applicable=[a for a in assessments if a.outcome!="not_applicable"]
    if not applicable:
        return Decision(ids,"N/A",_summary(a.reason for a in assessments),assessments)
    if all(a.outcome=="covered" for a in applicable):
        # Explain deferred timing and mixed applicability only when material.
        reasons=[a.reason for a in assessments if a.outcome=="not_applicable" or
                 a.timing in {"from_accession","membership_only"}]
        return Decision(ids,"F",_summary(reasons) or "—",assessments)
    if all(a.outcome=="absent" for a in applicable):
        return Decision(ids,"N",_summary(a.reason for a in applicable),assessments)
    return Decision(ids,"P",_summary(a.reason for a in applicable if a.outcome!="covered"),assessments)

def reconcile(first,review,*,first_complete,review_complete,first_issue="",review_issue="",language="sq"):
    if len(first)!=len(review) or any(a.requirement!=b.requirement for a,b in zip(first,review)):
        _fail("Review requirements do not match the source extraction")
    agreed=[]
    for a,b in zip(first,review):
        # The reviewer may remove redundant evidence, but may not introduce
        # an unreviewed basis for a positive classification. Disagreement in
        # legal effect, timing or applicability remains unresolved.
        old={eid for eid,_ in a.evidence}
        new={eid for eid,_ in b.evidence}
        same=(a.outcome,a.timing,a.na_basis)==(b.outcome,b.timing,b.na_basis)
        if same and new.issubset(old):
            agreed.append(b)
        else:
            shared=tuple((eid,q) for eid,q in b.evidence if eid in old)
            reason=("Vlerësimi dhe kontrolli juridik nuk përputhen." if language=="sq"
                    else "Initial assessment and legal review disagree.")
            agreed.append(replace(b,outcome="unresolved",evidence=shared,na_basis="",reason=reason))
    return derive_decision(agreed,complete=first_complete and review_complete,
                           issue=review_issue or first_issue,language=language)
