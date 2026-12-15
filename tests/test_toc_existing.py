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

    def test_clean_export_keeps_legal_comments_not_technical_notices(self):
        data=sample("en")
        p=import_existing_toc("table.docx",data,"en")
        evidence=[Evidence("D1U1","Law 79/2021","3.1","The authority performs checks.","law.pdf | SHA256 dummy")]
        failure=Finding((),"","The assessment did not pass requirement and evidence validation.")
        word=export_analysis(data,p.units,{"1.1":failure},evidence,
            scope="Legjislacioni në fuqi",language="en",preserve_existing=True,targeted_analysis=True)
        doc=Document(BytesIO(word))
        self.assertEqual(doc.tables[0].rows[3].cells[6].text,"")
        self.assertIn("Partial assessment",doc.tables[0].rows[0].cells[2].text)
        self.assertNotIn("SHA256", "\n".join(p.text for p in doc.paragraphs))
        self.assertEqual([p.text for p in doc.paragraphs],[p.text for p in Document(BytesIO(data)).paragraphs])
        finding=Finding(("D1U1",),"P","Reporting requirement not covered.")
        word=export_analysis(data,p.units,{"1.1":finding},evidence,
            scope="Legjislacioni në fuqi",language="en",preserve_existing=True)
        self.assertEqual(Document(BytesIO(word)).tables[0].rows[3].cells[6].text,"Reporting requirement not covered.")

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

    def test_chapter_rows_preserved_without_legal_analysis(self):
        def heading_rows(doc):
            table=doc.tables[0]
            heading=table.add_row()
            heading.cells[1].text="KAPITULLI I\nDISPOZITA TË PËRGJITHSHME"
            table.rows[3]._tr.addprevious(heading._tr)
            table.add_row()
        data=change(sample("sq"),heading_rows)
        p=import_existing_toc("table.docx",data,"sq")
        self.assertEqual([u.reference for u in p.units],["1.1"])
        evidence=[Evidence("D1U1","Ligj nr. 79/2021","3.1","Autoriteti kryen kontrolle.","law.pdf")]
        word=export_analysis(data,p.units,{"1.1":Finding(("D1U1",),"F","—")},evidence,
            scope="Legjislacioni në fuqi",language="sq",preserve_existing=True)
        require_preserved_cells(data,word)
        table=Document(BytesIO(word)).tables[0]
        self.assertEqual(table.rows[3].cells[1].text,"KAPITULLI I\nDISPOZITA TË PËRGJITHSHME")
        self.assertEqual(table.rows[3].cells[5].text,"")
        self.assertEqual(table.rows[4].cells[5].text,"F")
        self.assertEqual(table.rows[5].cells[5].text,"")

    def test_unreferenced_normative_text_not_skipped(self):
        data=change(sample(),lambda d:setattr(d.tables[0].rows[3].cells[0],"text",""))
        with self.assertRaisesRegex(ValueError,"mungon referenca"):
            import_existing_toc("table.docx",data,"en")

    def test_heading_with_assessment_not_skipped(self):
        def modify(doc):
            row=doc.tables[0].add_row()
            row.cells[1].text="CHAPTER I\nGENERAL PROVISIONS"
            row.cells[5].text="F"
        data=change(sample(),modify)
        with self.assertRaisesRegex(ValueError,"mungon referenca"):
            import_existing_toc("table.docx",data,"en",allow_replace=True)

    def test_consolidated_law_title_and_amendment(self):
        source="LIGJ\nNr. 79/2021\nPËR TË HUAJT1\n(Ndryshuar me ligjin nr. 43/2025, datë 26.6.2025)\n(i përditësuar)\nNë mbështetje të neneve"
        title=national_reference_from_text(source)
        self.assertIn("79/2021",title)
        self.assertIn("PËR TË HUAJT",title)
        self.assertIn("43/2025",title)

if __name__=="__main__": unittest.main()
