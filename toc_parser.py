"""Phase 3: conservative structural refinement of the original legal text.

Every unit is a contiguous source span. Editorial locators in brackets
are not official numbering. DOCX paragraph boundaries are read from XML;
PDF line breaks alone are not treated as paragraph boundaries.
"""
from __future__ import annotations
from dataclasses import dataclass
from io import BytesIO
import re
from toc_builder import Provision, ARTICLE_HEADING, ANNEX_HEADING, TRANSITIONAL_HEADING
from toc_units import split_toc_units, PARAGRAPH, LETTER, ROMAN, DASH_ITEM, _AL_LETTER

PARSER_REVISION=1
_MAX_UNITS=750
_ANNEX=re.compile(r"(?i)^(?:Annex|Aneksi|Aneks|Shtojca)\s+(?:[IVXLCDM]+|\d+|[A-Z])")
_ARTICLE=re.compile(r"(?i)^(?:Article|Neni)\s+(\d+[a-z]?(?:/\d+[a-z]?)?)\b")
_ENACT=re.compile(r"(?im)^[ \t]*(?:VENDOSI|VENDOS|URDHËROJ|UDHËZOJ)[ \t]*:[ \t]*$")
_ATTACHMENT=re.compile(r"(?im)^[ \t]*(?:RREGULL(?:I|ORE|ORJA)?[ \t]+TEKNIK(?:E|U|JA)?|RREGULLORJA|RREGULLORE)[ \t]*(?:$|[“\"«])")
_DECIMAL=re.compile(r"^[ \t]*(\d{1,3}(?:\.\d{1,3}){1,6})\.?[ \t]+(?=[A-ZËÇ])")
_MODAL=re.compile(r"(?i)\b(?:shall|must|may|is required to|are required to|is prohibited|duhet|ndalohet|detyrohet|detyrohen|mund të|zbatohet|zbatohen|ka të drejtë|kanë të drejtë)\b")
_SENTENCE=re.compile(r"(?<=[.!?])[ \t]+(?=[A-ZËÇ])")
_ABBREV=re.compile(r"(?i)\b(?:no|nr|art|para|p|fig|etc|e\.g|i\.e|dat|shih|dr|mr|ms)\.$")
_TERMINAL=re.compile(r"[.!?][”\"’')\]]?$")
_STRUCTURAL=re.compile(r"(?i)^(?:CHAPTER|SECTION|TITLE|KREU|KAPITULLI|SEKSIONI|PJESA|TITULLI)\s+(?:[IVXLCDM]+|\d+)\b")

@dataclass(frozen=True)
class Layout:
    paragraphs: frozenset[int]=frozenset()
    tables: tuple[tuple[int,int],...]=()
    table_rows: tuple[int,...]=()
    complex_tables: bool=False

def document_layout(filename,data,text):
    """Return offsets matching the exact extraction, not guessed line breaks."""
    if not filename.lower().endswith(".docx"):
        return Layout()
    from docx import Document
    doc=Document(BytesIO(data))
    parts=[];paragraphs=set();tables=[];rows=[];cursor=0;complex_tables=False
    for block in doc.iter_inner_content():
        if hasattr(block,"rows"):
            pieces=[]
            start=cursor
            for row in block.rows:
                cells=row.cells
                # Merged cells/nested tables cannot be safely interpreted by
                # the simple tab-separated representation used upstream.
                if len({id(cell._tc) for cell in cells})!=len(cells) or any(
                    cell.tables or cell._tc.xpath(".//w:drawing") or
                    cell._tc.xpath("./w:tcPr/w:vMerge") or
                    cell._tc.xpath("./w:tcPr/w:gridSpan") for cell in cells
                ):
                    complex_tables=True
                rows.append(cursor)
                line="\t".join(cell.text for cell in cells)
                pieces.append(line);cursor+=len(line)+1
            content="\n".join(pieces)
            tables.append((start,start+len(content)))
            # The row separator already accounts for the block separator.
            parts.append(content)
        else:
            paragraphs.add(cursor)
            content=block.text
            parts.append(content);cursor+=len(content)+1
    if "\n".join(parts)!=text:
        # Never use a misaligned metadata map.
        return Layout(complex_tables=bool(tables))
    return Layout(frozenset(paragraphs),tuple(tables),tuple(rows),complex_tables)

def _table_at(layout,offset):
    return any(a<=offset<=b for a,b in layout.tables)

def _lines(text):
    offset=0
    for line in text.split("\n"):
        yield offset,line
        offset+=len(line)+1

def _marker(line):
    return bool(PARAGRAPH.match(line) or LETTER.match(line) or
                _AL_LETTER.match(line) or ROMAN.match(line) or DASH_ITEM.match(line))

def _refbase(ref):
    return re.sub(r"(?i)^(?:Article|Neni)\s+(?=\d)","",ref)

def _split_at(text,boundaries,initial_ref):
    """Split only at verified offsets; whitespace separators are retained."""
    points=[(0,initial_ref)]
    for pos,ref in sorted(boundaries):
        if 0<pos<len(text) and pos>points[-1][0]:
            points.append((pos,ref))
    result=[]
    for i,(start,ref) in enumerate(points):
        end=points[i+1][0] if i+1<len(points) else len(text)
        segment=text[start:end]
        # Omit only the original separator newline at a boundary. Spaces
        # within a sentence or at its end remain part of a source span.
        if i+1<len(points) and segment.endswith("\n"):
            segment=segment[:-1]
        if not segment.strip():
            raise ValueError("Empty structural unit")
        result.append(Provision(ref,segment))
    return result

def _enacting_units(text):
    """Return a preamble, explicit national dispositive, and remaining act.

    Only an explicit Albanian enacting formula followed by numbered points
    is accepted. A new attachment has its own article namespace relative
    to the dispositive. No automatic consolidation of amending instruments.
    """
    formula=_ENACT.search(text)
    if not formula:
        return [],text
    tail_start=formula.end()
    if tail_start<len(text) and text[tail_start]=="\n":
        tail_start+=1
    tail=text[tail_start:]
    first_article=next((i for i,line in _lines(tail) if ARTICLE_HEADING.fullmatch(line.strip()) or ANNEX_HEADING.fullmatch(line.strip())),len(tail))
    attach=_ATTACHMENT.search(tail[:first_article])
    stop=attach.start() if attach else first_article
    body=tail[:stop]
    numbered=[(i,PARAGRAPH.match(line)) for i,line in _lines(body) if PARAGRAPH.match(line)]
    if not numbered or (numbered[0][1].group(1) or numbered[0][1].group(2))!="1":
        return [],text
    if body[:numbered[0][0]].strip():
        return [],text
    nums=[int(m.group(1) or m.group(2)) for _,m in numbered]
    if nums!=list(range(1,len(nums)+1)):
        raise ValueError("Ambiguous national enacting points")
    result=[Provision("Introductory text / recitals",text[:tail_start].rstrip("\n"))]
    for k,(pos,m) in enumerate(numbered):
        end=numbered[k+1][0] if k+1<len(numbered) else len(body)
        segment=body[pos:end].rstrip("\n")
        result.append(Provision("Dispozitivi "+(m.group(1) or m.group(2)),segment))
    return result,tail[stop:]

def _refine(unit,start,layout):
    ref=unit.reference
    if ref=="Introductory text / recitals" or ref.startswith("Unstructured"):
        return [unit]
    text=unit.text
    base=_refbase(ref)
    lines=list(_lines(text))
    cuts=[]
    # A letter list with a genuine preceding chapeau must not attribute its
    # introductory wording to the first letter. Keep the article title here.
    match=re.fullmatch(r"(\d+[a-z]?(?:/\d+[a-z]?)?)\.a",base,re.I)
    if match:
        for pos,line in lines:
            if pos and re.match(r"^\s*(?:\(a\)|a\))\s",line,re.I) and text[:pos].rstrip().endswith(":") and _MODAL.search(text[:pos]):
                cuts.append((pos,ref))
                ref=match.group(1)
                break
    # Technical annex headings: only a visible multi-level number followed
    # by a capitalised heading/sentence, never an arbitrary decimal cell.
    annex=_ANNEX.match(base)
    if annex:
        namespace=annex.group(0)
        for pos,line in lines:
            if not pos or "\t" in line or _table_at(layout,start+pos):
                continue
            m=_DECIMAL.match(line)
            if m:
                new_ref=namespace+"."+m.group(1)
                if new_ref!=ref:
                    cuts.append((pos,new_ref))
    # Word paragraph starts are genuine layout boundaries. Split only
    # independent, modal-bearing paragraphs after a complete sentence.
    # Never split titles, explicit list markers, table rows or clauses
    # following a colon/semicolon as if they were new legal paragraphs.
    paragraph_number=1
    for pos,line in lines:
        if not pos or start+pos not in layout.paragraphs or _table_at(layout,start+pos):
            continue
        before=text[:pos].rstrip()
        if (_marker(line) or _STRUCTURAL.match(line.strip()) or
            ARTICLE_HEADING.fullmatch(line.strip()) or ANNEX_HEADING.fullmatch(line.strip()) or TRANSITIONAL_HEADING.fullmatch(line.strip())):
            continue
        if before and _TERMINAL.search(before) and _MODAL.search(line) and re.match(r"^[ \t]*[A-ZËÇ]",line):
            paragraph_number+=1
            cuts.append((pos,base+" [p"+str(paragraph_number)+"]"))
    # Simple annex tables: retain row and cell order. The flattened text is
    # a source span; this is not a claim of exact visual table reproduction.
    if annex and not layout.complex_tables:
        row_number=0
        for pos,line in lines:
            if start+pos in layout.table_rows:
                row_number+=1
                if pos:
                    cuts.append((pos,base+" [r"+str(row_number)+"]"))
    segments=_split_at(text,cuts,ref)
    # Independently worded legal sentences in the same source paragraph.
    # Avoid guessing on PDF visual wraps, tables, abbreviations or numbering.
    result=[]
    for segment in segments:
        if not layout.paragraphs or "\t" in segment.text or _ANNEX.match(segment.reference):
            result.append(segment);continue
        sentence_cuts=[]
        sentence_number=1
        for m in _SENTENCE.finditer(segment.text):
            left=segment.text[:m.start()]
            right=segment.text[m.end():].split("\n",1)[0]
            previous=left.rsplit("\n",1)[-1]
            if (_ABBREV.search(left) or re.search(r"\b\d+\.$",left) or
                not _MODAL.search(previous) or not _MODAL.search(right) or
                re.match(r"^(?:Article|Neni|Annex|Shtojca)\s+\d",right,re.I) or
                len(previous.split())<4 or len(right.split())<4):
                continue
            sentence_number+=1
            sentence_cuts.append((m.end(),_refbase(segment.reference)+" [s"+str(sentence_number)+"]"))
        result.extend(_split_at(segment.text,sentence_cuts,segment.reference))
    return result

def _attach_structure_headings(units):
    result=list(units)
    for i in range(1,len(result)):
        current=result[i]
        if not re.match(r"(?i)^(?:(?:Neni|Article)\s+)?\d",current.reference):
            continue
        prev=result[i-1]
        lines=prev.text.split("\n")
        for j in range(len(lines)-1,-1,-1):
            if not _STRUCTURAL.match(lines[j].strip()):
                continue
            trailing=[line.strip() for line in lines[j+1:] if line.strip()]
            # Only compact title material, not operative prose.
            if len(trailing)>3 or any(len(line)>140 or _MODAL.search(line) or _marker(line) or _TERMINAL.search(line) for line in trailing):
                break
            body="\n".join(lines[:j])
            heading="\n".join(lines[j:])
            if body.strip():
                result[i-1]=Provision(prev.reference,body)
                result[i]=Provision(current.reference,heading+"\n"+current.text)
            break
    return result

def split_document_units(text,*,filename="",data=None,national=False):
    """Production parser. The legacy parser remains a compatibility API."""
    text=text.replace("\r\n","\n").replace("\r","\n")
    layout=document_layout(filename,data,text) if data is not None else Layout()
    prefix,remaining=_enacting_units(text) if national else ([],text)
    masked=remaining
    if layout.tables and remaining:
        offset=len(text)-len(remaining)
        chars=list(remaining)
        for pos,line in _lines(remaining):
            if _table_at(layout,offset+pos) and line.strip():
                # Replace first non-space character only in the temporary
                # structural view. Length and line offsets remain identical.
                p=pos+len(line)-len(line.lstrip())
                if p<len(chars): chars[p]="¤"
        masked="".join(chars)
    legacy=split_toc_units(masked,max_units=1800 if national else _MAX_UNITS) if masked.strip() else []
    if masked!=remaining:
        restored=[];at=0
        for u in legacy:
            pos=masked.find(u.text,at)
            if pos<0 or masked[at:pos].strip():
                raise AssertionError("Table layout and text offsets disagree")
            end=pos+len(u.text)
            restored.append(Provision(u.reference,remaining[pos:end]))
            at=end
        if masked[at:].strip(): raise AssertionError("Unmapped table text")
        legacy=restored
    if prefix and legacy and legacy[0].reference=="Introductory text / recitals":
        # The attached instrument title is operative context, not a second
        # preamble to discard. Preserve it with the first attached article.
        title=legacy.pop(0).text
        if not legacy:
            raise ValueError("Attached act has no identifiable provisions")
        legacy[0]=Provision(legacy[0].reference,title+"\n"+legacy[0].text)
    units=_attach_structure_headings(prefix+legacy)
    out=[];cursor=0;annex_namespace=""
    for unit in units:
        start=text.find(unit.text,cursor)
        if start<0 or text[cursor:start].strip():
            raise AssertionError("Source units are not contiguous")
        cursor=start+len(unit.text)
        found=_ANNEX.match(unit.reference)
        if found:
            annex_namespace=found.group(0)
        elif annex_namespace and re.match(r"(?i)^(?:(?:Neni|Article)\s+)?\d",unit.reference):
            # Articles explicitly inside an annex are not main-act articles.
            unit=Provision(annex_namespace+" / Article "+_refbase(unit.reference),unit.text)
        out.extend(_refine(unit,start,layout))
    if text[cursor:].strip():
        raise AssertionError("Unmapped source text")
    cursor=0
    for unit in out:
        start=text.find(unit.text,cursor)
        if start<0 or text[cursor:start].strip():
            raise AssertionError("Refined unit changed or omitted source text")
        cursor=start+len(unit.text)
    if text[cursor:].strip():
        raise AssertionError("Refined units omitted source text")
    limit=1800 if national else _MAX_UNITS
    if len(out)>limit:
        raise ValueError(f"Too many legal units (more than {limit}); split the document.")
    return out

def supported_national_tables(filename,data,text,units):
    """Allow only simple annex tables with independently located source rows."""
    layout=document_layout(filename,data,text)
    if not layout.tables or layout.complex_tables:
        return False
    cursor=0;spans=[]
    for unit in units:
        start=text.find(unit.text,cursor)
        if start<0:
            return False
        end=start+len(unit.text);cursor=end
        spans.append((start,end,unit.reference))
    return all(any(a<=row<=b and _ANNEX.match(ref) for a,b,ref in spans)
               for row in layout.table_rows)
