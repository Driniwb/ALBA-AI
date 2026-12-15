"""Article-level candidate reuse for quota-efficient, evidence-bound ToC analysis.

Retrieval is local and deterministic, never proof of completeness or legal
equivalence. Every row has a separate query, source anchors and review.
"""
from collections import defaultdict
import re
from toc_builder import Provision
from toc_context import path
from toc_progressive import PreparedCorpus
from toc_retrieval import LegalIndex, linked_evidence, needs_shortlist

MAX_ROW_CANDIDATES=22
MAX_ROW_CHARS=24000
MAX_ARTICLE_CANDIDATES=16

def article_key(reference):
    parts=path(reference)
    if len(parts)>=3 and parts[1]=="@article":
        return parts[:3]
    if not parts:
        return (reference,)
    # Existing tables may use a comma before an editorial subparagraph.
    return (parts[0].rstrip(","),)

class ArticleMap:
    def __init__(self,units,evidence,translations=None,*,index=None,corpus=None):
        self.units=tuple(units)
        self.evidence=tuple(evidence)
        self.index=index if index is not None else LegalIndex(evidence)
        self.corpus=corpus if corpus is not None else PreparedCorpus(evidence)
        if self.index.evidence!=self.evidence or self.corpus.evidence!=self.evidence:
            raise ValueError("Article map source mismatch.")
        self.translations=dict(translations or {})
        self.groups=defaultdict(list)
        for unit in self.units:
            self.groups[article_key(unit.reference)].append(unit)
        self.shared={}
        self.rows={}
        for key,group in self.groups.items():
            # Reuse the best matches for the combined article. Large articles
            # also get individual searches; never substitute a summary for law.
            combined="\n\n".join(u.text+"\n"+self.translations.get(u.reference,"") for u in group)
            ranked,_=self.index.select(Provision("Article group",combined))
            self.shared[key]=tuple(e.id for e in ranked[:MAX_ARTICLE_CANDIDATES])
        for unit in self.units:
            self.rows[unit.reference]=self._select(unit)

    def _select(self,unit):
        if not needs_shortlist(self.evidence) and sum(self.corpus.costs.values())<=MAX_ROW_CHARS:
            return self.evidence
        ranked,_=self.index.select(unit,self.translations.get(unit.reference,""))
        shared=[self.corpus.by_id[i] for i in self.shared[article_key(unit.reference)]]
        chosen={};size=0
        def add(e):
            nonlocal size
            if e.id in chosen:
                return True
            parents=self.corpus.trees[(e.act,e.source)].ancestors(e)
            additions=[p for p in (*parents,e) if p.id not in chosen]
            cost=sum(self.corpus.costs[p.id] for p in additions)
            if len(chosen)+len(additions)>MAX_ROW_CANDIDATES or size+cost>MAX_ROW_CHARS:
                return False
            for p in additions:
                chosen[p.id]=p
            size+=cost
            return True
        # Guarantee a row-specific search before borrowing article matches.
        for e in ranked[:8]: add(e)
        for e in shared[:6]: add(e)
        linked=0
        for e in list(chosen.values()):
            for hit in linked_evidence(e,self.evidence):
                if hit.id not in chosen and add(hit):
                    linked+=1
                if linked>=4: break
            if linked>=4: break
        for e in ranked[8:]: add(e)
        return tuple(chosen.values())

    def candidates(self,unit):
        if unit not in self.units:
            raise ValueError("Unknown EU source unit.")
        selected=self.rows[unit.reference]
        return selected,len(selected)==len(self.evidence)
