"""Regression tests for phase 3 structural parsing."""
from io import BytesIO
import unittest
from docx import Document
from toc_builder import extract_document
from toc_parser import split_document_units, supported_national_tables

def make_doc(*paragraphs):
    doc=Document()
    for paragraph in paragraphs:
        doc.add_paragraph(paragraph)
    buf=BytesIO()
    doc.save(buf)
    return buf.getvalue()

class AdvancedParserTests(unittest.TestCase):
    def assert_source_preserved(self,text,units):
        cursor=0
        for unit in units:
            pos=text.find(unit.text,cursor)
            self.assertGreaterEqual(pos,0)
            self.assertFalse(text[cursor:pos].strip())
            cursor=pos+len(unit.text)
        self.assertFalse(text[cursor:].strip())
        self.assertEqual(len({u.reference for u in units}),len(units))

    def test_word_paragraphs_and_independent_sentences(self):
        data=make_doc("Article 1","1. The competent authority shall inspect all vehicles. The operator must retain inspection records.","The authority shall publish the results.")
        text=extract_document("act.docx",data).text
        units=split_document_units(text,filename="act.docx",data=data)
        self.assertEqual([u.reference for u in units],["1.1","1.1 [s2]","1.1 [p2]"])
        self.assert_source_preserved(text,units)

    def test_pdf_wrapping_does_not_imply_paragraphs(self):
        text="Article 1\n1. The competent authority shall examine the\nvehicle and must report the result.\nThe operator shall provide information."
        units=split_document_units(text,filename="act.pdf")
        self.assertEqual([u.reference for u in units],["1.1"])
        self.assert_source_preserved(text,units)

    def test_chapeau_and_article_title_preserved(self):
        text="Article 2\nRequirements\nThe authority shall ensure that:\n(a) vehicles are safe;\n(b) drivers are trained."
        units=split_document_units(text)
        self.assertEqual([u.reference for u in units],["2","2.a","2.b"])
        self.assertIn("shall ensure",units[0].text)
        self.assertNotIn("(a)",units[0].text)
        self.assert_source_preserved(text,units)

    def test_enacting_points_and_attached_regulation(self):
        text="VENDIM\nVENDOSI:\n1. Miratimin e rregullit teknik.\n2. Ky vendim hyn në fuqi pas botimit.\nRREGULLI TEKNIK\nNeni 1\nQëllimi\n1. Zbatohen kërkesat."
        units=split_document_units(text,national=True)
        self.assertEqual([u.reference for u in units],["Introductory text / recitals","Dispozitivi 1","Dispozitivi 2","1.1"])
        self.assertIn("RREGULLI TEKNIK",units[-1].text)
        self.assert_source_preserved(text,units)

    def test_annex_decimal_and_nested_article_namespace(self):
        text="Article 1\n1. The rules apply.\nANNEX I\nTechnical requirements\n1.1. Equipment\n1.2. Tests\nArticle 1\n1. The test shall be conducted."
        units=split_document_units(text)
        self.assertIn("ANNEX I.1.2", [u.reference for u in units])
        self.assertIn("ANNEX I.1.1", [u.reference for u in units])
        # An article inside the annex must not duplicate the main article.
        self.assert_source_preserved(text,units)

    def test_chapter_is_not_excluded_as_preamble(self):
        text="DIRECTIVE 2025/1\nCHAPTER I\nGENERAL PROVISIONS\nArticle 1\n1. The rules apply."
        units=split_document_units(text)
        self.assertEqual(units[0].text,"DIRECTIVE 2025/1")
        self.assertTrue(units[1].text.startswith("CHAPTER I"))
        self.assert_source_preserved(text,units)

    def test_simple_annex_table_rows_keep_original_cells(self):
        doc=Document()
        doc.add_paragraph("Neni 1")
        doc.add_paragraph("1. Zbatohen kërkesat.")
        doc.add_paragraph("SHTOJCA I")
        doc.add_paragraph("Parametrat")
        t=doc.add_table(rows=2,cols=2)
        t.cell(0,0).text="Parametri"
        t.cell(0,1).text="Vlera"
        t.cell(1,0).text="1."
        t.cell(1,1).text="10 kPa"
        buf=BytesIO();doc.save(buf);data=buf.getvalue()
        text=extract_document("act.docx",data).text
        units=split_document_units(text,filename="act.docx",data=data,national=True)
        self.assertTrue(supported_national_tables("act.docx",data,text,units))
        self.assertTrue(any("1.\t10 kPa" in u.text for u in units))
        self.assert_source_preserved(text,units)

if __name__=="__main__":
    unittest.main()
