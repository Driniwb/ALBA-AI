"""Phase 1: session-local, source-bound multilingual legal retrieval.

Ranking is a search aid, never a legal conclusion. The index contains only
uploaded source units and is not persisted. No external legal database lookup.
"""
from __future__ import annotations
from collections import Counter
import math
import re
import unicodedata
import requests
from privacy_guard import scan_text_fields

MODEL = "@cf/baai/bge-m3"
API_ROOT = "https://api.cloudflare.com/client/v4/accounts"
MAX_CANDIDATES = 40
MAX_CONTEXT = 36000
MAX_EMBED_CHARS = 8000
BATCH_SIZE = 16
BATCH_CHARS = 32000
MAX_EMBED_BATCHES = 128

# Retrieval-only bilingual concepts; these are not translations or legal
# equivalence rules. Use full-word prefixes and retain original source text.
_CONCEPTS = (
    ("certificat", "certifik", "certificat"),
    ("authoris", "authoriz", "autoriz"),
    ("licenc", "licens"),
    ("inspect", "inspekt", "kontroll"),
    ("supervis", "mbikeqyr", "oversight"),
    ("competent", "kompetent"),
    ("authorit", "autoritet"),
    ("report", "raport"),
    ("notif", "njoft"),
    ("sanction", "sanksion", "penalt", "gjobe", "gjobat"),
    ("exempt", "perjasht", "derog"),
    ("requirement", "kerkes"),
    ("obligation", "detyrim"),
    ("responsib", "pergjegj"),
    ("recognit", "recognis", "njohj"),
    ("conform", "konform", "perputh"),
    ("assessment", "vleres"),
    ("market", "treg"),
    ("dangerous", "rreziksh"),
    ("pressure", "presion"),
    ("equipment", "pajis"),
    ("transport", "carriage"),
    ("navigation", "navigim"),
    ("airspace", "hapesir"),
    ("aircraft", "avion"),
    ("service", "sherbim"),
    ("safety", "siguri"),
    ("security", "siguri"),
    ("periodic", "periodik"),
    ("annual", "vjetor"),
    ("training", "trajnim"),
    ("appeal", "ankim"),
    ("accession", "anetares"),
    ("operator", "operat"),
    ("manufacturer", "prodhues"),
    ("importer", "importues"),
    ("distributor", "shperndares"),
    ("establish", "themel", "krij"),
    ("withdraw", "terheq"),
    ("revocation", "revok"),
    ("deadline", "afat"),
    ("independent", "pavarur"),
    ("register", "regjist"),
    ("information", "informacion"),
    ("interoperab", "ndervepr"),
    ("railway", "hekurudh"),
    ("vehicle", "automjet", "mjet"),
    ("driver", "drejtues"),
    ("worker", "punetor"),
)
_STOP = set("shall this that with from which their there under those these where member states article paragraph directive regulation such other have been must shall neni pika ligji rregullore direktive kete kesaj ketyre sipas duhet mund jane eshte edhe perkatese perkatës".split())

def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFKD",text.casefold())
                   if not unicodedata.combining(c))

def tokens(text):
    words={w for w in re.findall(r"[^\W\d_]{3,}",_fold(text)) if w not in _STOP}
    concepts={"concept:"+str(i) for i,roots in enumerate(_CONCEPTS)
              if any(w.startswith(root) for w in words for root in roots)}
    return words|concepts

def reference_key(ref):
    ref=re.sub(r"(?i)^(?:Article|Neni)\s+","",ref.strip())
    return re.sub(r"(?i)^(?:ANNEX|ANEKSI|ANEKS|SHTOJCA)\s+","annex ",ref).casefold()

# An explicit external reference must identify a uniquely supplied act.
# Similar titles or article numbers never establish a cross-act connection.
_ACT_NUMBER=re.compile(r"(?i)\b(?:ligj(?:i|it)?|vendim(?:i|it)?|udh[ëe]zim(?:i|it)?|urdh[ëe]r(?:i|it)?|rregullore(?:s)?|law|decision|instruction|order|regulation)\s+(?:nr\.?\s*|no\.?\s*)?(\d+(?:[/\-]\d+)?)\b")
_LINK=re.compile(r"(?i)\b(?:sipas|parashikuar në|përcaktuar në|në përputhje me|under|pursuant to|referred to in|in accordance with)\s+(?:neni|nenit|article)\s+(\d+[a-z]?)(?:\s*(?:\(\s*(\d+)\s*\)|(?:,?\s+pika|,?\s+paragraph)\s+(\d+)))?\b")
_EXTERNAL=re.compile(r"(?i)^\s*(?:,?\s*(?:të|së|i|e|of)\s+)(?:ligj(?:i|it)?|vendim(?:i|it)?|udh[ëe]zim(?:i|it)?|urdh[ëe]r(?:i|it)?|rregullore(?:s)?|law|decision|instruction|order|regulation)\b")
def linked_evidence(e,evidence):
    for m in _LINK.finditer(e.text):
        ref=m.group(1).casefold()
        point=m.group(2) or m.group(3)
        if point: ref+="."+point
        target=(e.act,e.source)
        tail=e.text[m.end():m.end()+160]
        if _EXTERNAL.match(tail):
            actno=_ACT_NUMBER.search(tail)
            if not actno: continue
            matches=set()
            for hit in evidence:
                label=_ACT_NUMBER.search(hit.act)
                if label and label.group(1)==actno.group(1):
                    matches.add((hit.act,hit.source))
            if len(matches)!=1: continue
            target=next(iter(matches))
        for hit in evidence:
            loc=reference_key(hit.reference)
            if (hit.act,hit.source)==target and (loc==ref or loc.startswith(ref+".") or loc.startswith(ref+" [")):
                yield hit

def _cost(e):
    return len(e.text)+len(e.act)+len(e.reference)+180

def needs_shortlist(evidence):
    return len(evidence)>MAX_CANDIDATES or sum(_cost(e) for e in evidence)>MAX_CONTEXT

def _normalise(vector):
    if not isinstance(vector,list) or not vector or any(
        isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in vector
    ):
        raise ValueError("Invalid embedding vector")
    norm=math.sqrt(sum(v*v for v in vector))
    if not norm or not math.isfinite(norm):
        raise ValueError("Invalid embedding norm")
    return tuple(v/norm for v in vector)

def _vectors(payload,n):
    if not isinstance(payload,dict) or payload.get("success") is False:
        raise ValueError("Embedding service returned an error")
    result=payload.get("result",payload)
    if not isinstance(result,dict):
        raise ValueError("Invalid embedding result")
    data=result.get("data")
    if not isinstance(data,list) or len(data)!=n:
        raise ValueError("Missing embedding results")
    # Native API returns ordered vectors; OpenAI-compatible shape carries indices.
    if all(isinstance(x,dict) for x in data):
        if sorted(x.get("index",-1) for x in data)!=list(range(n)):
            raise ValueError("Invalid embedding indices")
        data=[x.get("embedding") for x in sorted(data,key=lambda x:x["index"])]
    vectors=[_normalise(v) for v in data]
    if len({len(v) for v in vectors})!=1:
        raise ValueError("Inconsistent embedding dimensions")
    return vectors

def _embed_batch(texts,account,token,post):
    # All inputs must pass public-law screening independently, before sending.
    if any(scan_text_fields(t,public_legal=True).blocked for t in texts):
        raise ValueError("Embedding source did not pass screening")
    response=post(f"{API_ROOT}/{account}/ai/run/{MODEL}",
        headers={"Authorization":f"Bearer {token}","Content-Type":"application/json"},
        json={"text":texts},timeout=30)
    if response.status_code!=200:
        raise ValueError("Embedding service unavailable")
    return _vectors(response.json(),len(texts))

class LegalIndex:
    """In-memory index for one upload session. Never exposes model-generated text."""
    def __init__(self,evidence):
        self.evidence=tuple(evidence)
        if len({e.id for e in self.evidence})!=len(self.evidence):
            raise ValueError("Duplicate evidence IDs")
        self.terms={e.id:tokens(e.text) for e in self.evidence}
        self.frequency=Counter(t for terms in self.terms.values() for t in terms)
        self.vectors={}
        self.queries={}
        self.mode="local"

    def build_semantic(self,units,*,account,token,post=None):
        """Embed bounded batches once. Any service failure gives explicit local fallback.

        Long units are embedded as source fragments, retaining their original IDs.
        If the indexing budget is exceeded, local retrieval remains available.
        Small corpora fit in the legal-analysis prompt and need no embedding calls.
        """
        if not needs_shortlist(self.evidence):
            self.mode="all"
            return self
        if not account or not token:
            self.mode="fallback"
            return self
        post=post or requests.post
        items=[("national",e.id,e.text) for e in self.evidence]
        items += [("eu",u.reference,u.text) for u in units]
        eligible=[]
        for kind,key,source in items:
            for start in range(0,len(source),MAX_EMBED_CHARS):
                eligible.append((kind,key,source[start:start+MAX_EMBED_CHARS]))
        batches=[]
        batch=[]
        size=0
        for item in eligible:
            if batch and (len(batch)>=BATCH_SIZE or size+len(item[2])>BATCH_CHARS):
                batches.append(batch)
                batch=[];size=0
            batch.append(item);size+=len(item[2])
        if batch:
            batches.append(batch)
        if len(batches)>MAX_EMBED_BATCHES:
            self.mode="fallback"
            return self
        nv,qv={},{}
        try:
            dimension=None
            for batch in batches:
                vectors=_embed_batch([x[2] for x in batch],account,token,post)
                for (kind,key,_),vector in zip(batch,vectors):
                    if dimension is None: dimension=len(vector)
                    if len(vector)!=dimension: raise ValueError("Embedding dimension changed")
                    (nv if kind=="national" else qv).setdefault(key,[]).append(vector)
        except Exception:
            # Never expose remote payload, uploaded text, or authentication details.
            self.vectors={};self.queries={};self.mode="fallback"
            return self
        self.vectors,self.queries=nv,qv
        self.mode="semantic" if nv and qv else "fallback"
        return self

    def select(self,unit,translated_text=""):
        query=tokens(unit.text+"\n"+(translated_text or ""))
        target=reference_key(unit.reference)
        qv=self.queries.get(unit.reference)
        lexical={}
        semantic={}
        for e in self.evidence:
            lexical[e.id]=sum(math.log(1+(len(self.evidence)+1)/(1+self.frequency[t]))
                             for t in query & self.terms[e.id])
            v=self.vectors.get(e.id)
            if qv and v:
                semantic[e.id]=max(sum(a*b for a,b in zip(qpart,vpart)) for qpart in qv for vpart in v if len(qpart)==len(vpart))
        top=max(lexical.values(),default=0) or 1
        def score(e):
            # Numbering is a weak signal; a same-number candidate is separately
            # reserved even if it has no shared words. Semantic match can outrank it.
            sem=max(0,semantic.get(e.id,0))
            lex=lexical[e.id]/top
            return .65*sem+.30*lex+.08*(reference_key(e.reference)==target)
        ranked=sorted(self.evidence,key=score,reverse=True)
        result=[];ids=set();size=0
        def add(e):
            nonlocal size
            cost=_cost(e)
            if e.id in ids or len(result)>=MAX_CANDIDATES or size+cost>MAX_CONTEXT:
                return
            result.append(e);ids.add(e.id);size+=cost
        # Reserve exact reference and top semantic/lexical evidence before
        # expanding explicit local article references, so numbering cannot
        # dominate the shortlist or crowd out horizontal legislation.
        for e in ranked[:8]: add(e)
        exact=next((e for e in ranked if reference_key(e.reference)==target),None)
        if exact: add(exact)
        # Explicit cross-references: same act by default; uniquely identified
        # supplied external acts only. No inference from shared numbering.
        linked=0
        for e in list(result[:8]):
            for hit in linked_evidence(e,self.evidence):
                if hit.id not in ids:
                    add(hit)
                    if hit.id in ids: linked+=1
                if linked>=4: break
            if linked>=4: break
        for e in ranked: add(e)
        return result,len(result)==len(self.evidence)
