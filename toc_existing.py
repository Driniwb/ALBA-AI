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
        ref=cells[0].text
        key=_norm(ref)
        if not key or key in seen or len(ref)>160 or not cells[1].text.strip():
            raise ValueError(f"Rreshti {i}: referenca është bosh/e përsëritur ose mungon teksti.")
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
    if xml(x._tbl.tblGrid)!=xml(y._tbl.tblGrid):
        raise AssertionError("Existing ToC grid changed.")
    for i in range(len(x.rows)):
        for j in (0,1):
            if xml(x.rows[i].cells[j]._tc)!=xml(y.rows[i].cells[j]._tc):
                raise AssertionError("Existing EU cell formatting or content changed.")
    if [p.text for p in a.paragraphs]!=[p.text for p in b.paragraphs[:len(a.paragraphs)]]:
        raise AssertionError("Existing document paragraphs changed.")
