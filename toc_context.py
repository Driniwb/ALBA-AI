"""Shared legal hierarchy for EU units and national evidence.
References are locators, never proof of equivalence. Context is distinct
from the provision being assessed and is not copied into its Word row.
"""
import re
from collections import defaultdict

def key(ref):
    ref=re.sub(r"(?i)^(?:Neni|Article)\s+","",ref.strip())
    ref=re.sub(r"(?i)^(?:Annex|Aneksi|Aneks|Shtojca)\s+","annex ",ref)
    return ref.casefold()

def path(ref):
    ref=key(ref)
    # Preserve an annex-local article namespace separately from its
    # technical section numbers.
    if " / article " in ref:
        ns,tail=ref.split(" / article ",1)
        prefix=(ns,"@article")
    elif ref.startswith("annex "):
        ns,sep,tail=ref.partition(".")
        prefix=(ns,)
        if not sep:
            tail=""
    else:
        prefix=()
        tail=ref
    parts=[]
    for part in re.split(r"\.(?![^\[]*\])|\s+(?=\[)",tail):
        if part:
            # Split editorial locators without losing their parent.
            bits=re.findall(r"[^\[\]\s]+|\[[^\]]+\]",part)
            # The bracketed locator must remain a distinct path component.
            bits=re.findall(r"\[[^\]]+\]|[^\[\]\s]+",part)
            parts.extend(bits)
    return prefix+tuple(parts)

def is_prefix(parent,child):
    return len(parent)<len(child) and child[:len(parent)]==parent

class LegalTree:
    def __init__(self,units):
        self.units=tuple(units)
        self.paths=[path(u.reference) for u in self.units]
        self.by_path=defaultdict(list)
        for i,p in enumerate(self.paths):
            self.by_path[p].append(i)

    def ancestors(self,unit):
        p=path(unit.reference)
        # Only earlier source units may act as a parent. A duplicate path is
        # rejected by the importer; no cross-document inheritance.
        at=next((i for i,u in enumerate(self.units) if u is unit or u==unit),len(self.units))
        result=[]
        for n in range(1,len(p)):
            indices=[i for i in self.by_path.get(p[:n],[]) if i<at]
            if indices:
                result.append(self.units[indices[-1]])
        return result

    def context(self,unit,limit=12000):
        parents=self.ancestors(unit)
        p=path(unit.reference)
        # Prioritise genuine parents. For annex-local articles use the
        # local article group rather than the entire annex.
        root=p[:3] if len(p)>=3 and p[1]=="@article" else p[:1]
        related=[u for u,q in zip(self.units,self.paths)
                 if u!=unit and u not in parents and q[:len(root)]==root]
        def line(u):
            return u.reference+"\n"+u.text
        primary="\n\n".join(line(u) for u in parents)
        if len(primary)>limit:
            return primary,False
        parts=[primary] if primary else []
        used=len(primary)
        # Preserve parent context even if the full article is too long.
        # Other rows are supplemental, not a target for classification.
        for u in related:
            text=line(u)
            if used+len(text)+2<=limit:
                parts.append(text);used+=len(text)+2
        return "\n\n".join(parts),True

def national_trees(evidence):
    groups=defaultdict(list)
    for e in evidence:
        groups[(e.act,e.source)].append(e)
    return {k:LegalTree(v) for k,v in groups.items()}
