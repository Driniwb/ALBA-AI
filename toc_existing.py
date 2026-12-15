"""Import a previously prepared seven-column Word ToC without translating it.

The existing table is a user-supplied working source, not an authenticated EU
act. Preserve its actual row cells and document layout during analysis.
"""
from io import BytesIO
import hashlib
import re
from docx import Document
from toc_builder import Provision
from toc_language import detect_toc_language
from toc_workflow import PreparedToc
from privacy_guard import screen_upload, upload_block_message

HEADERS={
    "en":({"article"},{"text","text of the eu provision"},{"reference"},{"article"},
          {"content","text","content of the national provision"},{"concordance","conformity"},{"comments","remarks"}),
    "sq":({"neni"},{"teksti","teksti i dispozitës së be-së"},{"referenca"},{"neni"},
          {"përmbajtja","teksti","përmbajtja e dispozitës kombëtare"},{"përputhshmëria"},{"komente","shënime"}),
}
def _norm(value):
    return " ".join(value.casefold().split())

# A chapter/section heading is presentation structure, not a provision.
# Match the entire first line; do not skip an unnumbered normative paragraph.
_HEADING=re.compile(r"(?i)^(?:CHAPTER|SECTION|TITLE|PART|KAPITULLI|KREU|SEKSIONI|TITULLI|PJESA)\s+(?:[IVXLCDM]+|\d+|[A-Z])(?:\s*[–—:-]\s*.+)?$")

def structural_row(cells):
    """Only recognised standalone heading rows or entirely blank separators."""
    if len(cells)!=7 or any(c._tc.xpath(".//w:drawing | .//w:object | .//w:pict | .//w:fldSimple | .//w:instrText | .//w:hyperlink | .//w:numPr") or c.tables for c in cells):
        return False
    if any(c.text.strip() for c in (cells[0],*cells[2:])):
        return False
    lines=[line.strip() for line in cells[1].text.splitlines() if line.strip()]
    # In the standard layout a chapter heading and its short title occupy
    # at most two lines. Never infer a reference for actual legal text.
    return not lines or (len(lines)<=2 and bool(_HEADING.fullmatch(lines[0])) and
                         (len(lines)==1 or (len(lines[1])<=250 and lines[1].isupper())))

def operative_row_indices(table):
    """Physical row positions; preserve every skipped structural row in Word."""
    return [i for i in range(3,len(table.rows)) if not structural_row(table.rows[i].cells)]

def import_existing_toc(filename,data,language,*,allow_replace=False):
    if not filename.lower().endswith(".docx") or language not in HEADERS:
        raise ValueError("Ngarko tabelën ekzistuese Word (.docx) në gjuhën e zgjedhur.")
    checked=screen_upload(filename,data,public_legal=True,max_chars=400000)
    if checked.blocked:
        raise ValueError(upload_block_message(checked.reason))
    try:
        doc=Document(BytesIO(data))
    except Exception:
        raise ValueError("Tabela Word nuk mund të lexohet.") from None
    if len(doc.tables)!=1:
        raise ValueError("Kërkohet një tabelë e vetme ToC me shtatë kolona.")
    table=doc.tables[0]
    if len(table.columns)!=7 or not 4<=len(table.rows)<=753:
        raise ValueError("Tabela duhet të ketë shtatë kolona dhe 1–750 rreshta dispozitash.")
    top=table.rows[0].cells
    if len(top)!=7 or top[0]._tc is not top[1]._tc or any(c._tc is not top[2]._tc for c in top[2:]) or top[0]._tc is top[2]._tc:
        raise ValueError("Rreshti i titullit duhet të ketë bashkimet standarde 2+5.")
    if [c.text.strip() for c in table.rows[1].cells]!=list(map(str,range(1,8))):
        raise ValueError("Mungon rreshti standard me numrat e kolonave 1–7.")
    headers=table.rows[2].cells
    if len(headers)!=7 or any(_norm(c.text) not in variants for c,variants in zip(headers,HEADERS[language])):
        raise ValueError("Kokat e kolonave nuk përputhen me modelin ToC ose gjuhën e zgjedhur.")
    title=top[0].text.strip()
    if not title or len(title)>4000:
        raise ValueError("Titulli i aktit mungon ose është tepër i gjatë.")
    if doc.element.body.xpath(".//w:ins | .//w:del | .//w:moveFrom | .//w:moveTo"):
        raise ValueError("Prano ose refuzo ndryshimet e gjurmuara në Word përpara importit.")
    units=[];seen=set()
    for i,row in enumerate(table.rows[3:],1):
        cells=row.cells
        if len(cells)!=7 or len(row._tr.tc_lst)!=7 or any(c._tc.xpath("./w:tcPr/w:vMerge") for c in cells):
            raise ValueError(f"Rreshti {i} ka qeliza të bashkuara; kërkohet një referencë unike për çdo rresht.")
        if structural_row(cells):
            continue
        ref=cells[0].text
        key=_norm(ref)
        if not key:
            raise ValueError(f"Rreshti {i}: mungon referenca në kolonën 1; teksti nuk është titull strukturor i njohur.")
        if key in seen:
            raise ValueError(f"Rreshti {i}: referenca në kolonën 1 përsëritet.")
        if len(ref)>160:
            raise ValueError(f"Rreshti {i}: referenca në kolonën 1 është tepër e gjatë.")
        if not cells[1].text.strip():
            raise ValueError(f"Rreshti {i}: mungon teksti në kolonën 2.")
        if re.search(r"(?i)\b(?:preambul[ëa]?|recitals?|considerations|konsideratat)\b",ref):
            raise ValueError(f"Rreshti {i}: përjashto preambulën nga tabela operative.")
        # Unreadable fields, nested tables and drawing-only provisions must not
        # be silently omitted from the text analysed by the legal engine.
        for cell in cells[:2]:
            if cell.tables or cell._tc.xpath(".//w:object | .//w:fldSimple | .//w:instrText | .//w:pict | .//w:numPr | .//w:hyperlink"):
                raise ValueError(f"Rreshti {i} përmban elemente që kërkojnë verifikim manual.")
        if cells[1]._tc.xpath(".//w:drawing"):
            raise ValueError(f"Rreshti {i} përmban figurë normative; analiza tekstuale nuk e mbulon figurën.")
        if not allow_replace and any(c.text.strip() or c._tc.xpath(".//w:drawing | .//w:object") for c in cells[2:]):
            raise ValueError("Kolonat 3–7 përmbajnë vlerësime. Konfirmo zëvendësimin e tyre ose ngarko tabelën bosh.")
        seen.add(key)
        units.append(Provision(ref,cells[1].text))
    if not units:
        raise ValueError("Tabela nuk përmban dispozita operative për analizë.")
    detected=detect_toc_language(units)
    if detected!=language:
        raise ValueError("Gjuha e tekstit të BE-së nuk përputhet qartë me gjuhën e zgjedhur.")
    prepared=PreparedToc(source_id=hashlib.sha256(data).hexdigest()[:24],
        filename=filename,title=title,language=language,units=tuple(units),
        pictures={},warnings=("Existing user-supplied ToC; authentic act and translation not independently verified.",))
    return prepared


def require_preserved_cells(original,result):
    """Assert the original EU cell XML, headings and table grid are untouched."""
    from lxml import etree
    a=Document(BytesIO(original));b=Document(BytesIO(result))
    x=a.tables[0];y=b.tables[0]
    def xml(node):
        return etree.tostring(node,method="c14n")
    if len(x.rows)!=len(y.rows):
        raise AssertionError("Existing ToC row count changed.")
    if xml(x._tbl.tblGrid)!=xml(y._tbl.tblGrid):
        raise AssertionError("Existing ToC grid changed.")
    for i in range(len(x.rows)):
        for j in (0,1):
            if xml(x.rows[i].cells[j]._tc)!=xml(y.rows[i].cells[j]._tc):
                raise AssertionError("Existing EU cell formatting or content changed.")
    for i in range(3,len(x.rows)):
        if structural_row(x.rows[i].cells) and xml(x.rows[i]._tr)!=xml(y.rows[i]._tr):
            raise AssertionError("Existing structural row changed.")
    if [p.text for p in a.paragraphs]!=[p.text for p in b.paragraphs[:len(a.paragraphs)]]:
        raise AssertionError("Existing document paragraphs changed.")
