"""Existing Word ToC imports must preserve all EU cells and never translate them."""
import unittest
from io import BytesIO
from docx import Document
from docx.shared import Pt
from toc_builder import Provision
from toc_template import built_in_blank_toc,create_toc_using_template
from toc_existing import import_existing_toc,require_preserved_cells
from toc_analysis import Evidence,Finding,export_analysis
from toc_analysis_ui import national_reference_from_text

def sample(lang="en"):
    units=[Provision("1.1","1. The Member States shall ensure that the authority performs the checks.") if lang=="en"
           else Provision("1.1","1. Shtetet Anëtare sigurojnë që autoriteti kompetent të kryejë kontrollet.")]
    return create_toc_using_template(built_in_blank_toc(language=lang),units,
        "Directive 2014/36/EU" if lang=="en" else "Direktiva 2014/36/BE",output_language=lang)

def change(data,fn):
    doc=Document(BytesIO(data))
    fn(doc)
    stream=BytesIO();doc.save(stream)
    return stream.getvalue()

class ExistingTocTests(unittest.TestCase):
    def test_both_languages_import_without_retranslation(self):
        for lang in ("sq","en"):
            data=sample(lang)
            p=import_existing_toc("table.docx",data,lang)
            self.assertEqual(p.language,lang)
            self.assertEqual(p.units[0].text,Document(BytesIO(data)).tables[0].rows[3].cells[1].text)

    def test_analysis_preserves_exact_eu_xml(self):
        def style(doc):
            for cell in doc.tables[0].rows[3].cells[:2]:
                for run in cell.paragraphs[0].runs:
                    run.bold=True
                    run.font.size=Pt(13)
        data=change(sample(),style)
        p=import_existing_toc("table.docx",data,"en")
        evidence=[Evidence("D1U1","Law 79/2021","3.1","The authority performs checks.","law.pdf")]
        findings={"1.1":Finding(("D1U1",),"F","—")}
        word=export_analysis(data,p.units,findings,evidence,scope="Legjislacioni në fuqi",
                             language="en",preserve_existing=True)
        require_preserved_cells(data,word)
        row=Document(BytesIO(word)).tables[0].rows[3]
        self.assertEqual([c.text for c in row.cells[2:]],["1.1","3.1","The authority performs checks.","F","—"])

    def test_existing_assessment_requires_explicit_replace(self):
        data=change(sample(),lambda d:setattr(d.tables[0].rows[3].cells[5],"text","F"))
        with self.assertRaisesRegex(ValueError,"Kolonat 3"):
            import_existing_toc("table.docx",data,"en")
        self.assertEqual(len(import_existing_toc("table.docx",data,"en",allow_replace=True).units),1)

    def test_wrong_language_or_layout_blocked(self):
        with self.assertRaises(ValueError):
            import_existing_toc("table.docx",sample(),"sq")
        data=change(sample(),lambda d:setattr(d.tables[0].rows[1].cells[2],"text","9"))
        with self.assertRaisesRegex(ValueError,"1–7"):
            import_existing_toc("table.docx",data,"en")

    def test_consolidated_law_title_and_amendment(self):
        source="LIGJ\nNr. 79/2021\nPËR TË HUAJT1\n(Ndryshuar me ligjin nr. 43/2025, datë 26.6.2025)\n(i përditësuar)\nNë mbështetje të neneve"
        title=national_reference_from_text(source)
        self.assertIn("79/2021",title)
        self.assertIn("PËR TË HUAJT",title)
        self.assertIn("43/2025",title)

if __name__=="__main__": unittest.main()
