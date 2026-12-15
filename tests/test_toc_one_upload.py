"""Single-upload ToC Builder: entire source, no manual selectors, seven-column Word."""
from io import BytesIO
from pathlib import Path
import unittest

from docx import Document

from toc_workflow import prepare_toc, export_word, directive_title
from toc_translation import translation_warnings

ROOT = Path(__file__).resolve().parents[1]


def as_docx(text: str) -> bytes:
    doc = Document()
    for line in text.split("\n"):
        doc.add_paragraph(line)
    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


EN = (
    "DIRECTIVE 2010/35/EU\n"
    "The European Parliament and the Council of the European Union "
    "shall ensure the provisions of this Directive are applied.\n"
    "Article 1\nPurpose and scope\n"
    "1. This Directive establishes the requirements for the Member States.\n"
    "2. The competent authority shall ensure implementation.\n"
    "Article 2\nGeneral rules\n"
    "1. The Member States shall designate the competent authority.\n"
    "ANNEX I\nSafety provisions\n"
    "The conditions of this Annex shall apply to all Member States."
)
SQ = (
    "DIREKTIVA 2010/35/BE\n"
    "Shtetet Anëtare marrin masat për zbatimin e dispozitave të kësaj direktive.\n"
    "Neni 1\nFusha e zbatimit\n"
    "1. Kjo direktivë përcakton kërkesat sipas dispozitave të saj.\n"
    "2. Autoriteti kompetent zbaton kërkesat për transportin.\n"
    "Neni 2\nPërkufizimet\n"
    "1. Ky nen përcakton mjetet dhe pajisjet e transportit.\n"
    "ANEKSI I\nRregulla të veçanta\n"
    "Dispozitat e këtij aneksi zbatohen sipas ligjit."
)


class OneUploadTocTests(unittest.TestCase):
    def test_albanian_source_goes_direct_to_word_without_ai(self):
        source = prepare_toc("Direktiva_2010_35.docx", as_docx(SQ))
        self.assertEqual(source.language, "sq")
        self.assertIn("Neni 1", "\n".join(u.text for u in source.units))
        self.assertIn("ANEKSI I", "\n".join(u.text for u in source.units))
        self.assertEqual(len(source.units), 4)
        self.assertEqual(source.units[0].reference, "1.1")
        self.assertIn("Fusha e zbatimit", source.units[0].text)
        self.assertIn("1. Kjo", source.units[0].text)
        self.assertIn("DIREKTIVA 2010/35/BE", source.excluded_preamble)
        self.assertFalse(any(
            u.reference == "Introductory text / recitals" for u in source.units
        ))
        word = Document(BytesIO(export_word(source)))
        self.assertEqual(len(word.tables), 1)
        self.assertEqual(len(word.tables[0].columns), 7)
        self.assertEqual(len(word.tables[0].rows), len(source.units) + 3)
        for row in word.tables[0].rows[3:]:
            self.assertTrue(row.cells[1].text)
            self.assertTrue(all(
                not row.cells[i].text for i in range(2, 7)
            ))

    def test_english_requires_translation_then_exports_all_including_annex(self):
        source = prepare_toc("directive-2010-35.docx", as_docx(EN))
        self.assertEqual(source.language, "en")
        self.assertIn("ANNEX I", "\n".join(u.text for u in source.units))
        self.assertEqual(len(source.units), 4)
        with self.assertRaisesRegex(ValueError, "Përkthimi"):
            export_word(source)
        translations = {
            unit.reference: "Përkthimi në shqip: " + unit.text
            for unit in source.units
        }
        doc = Document(BytesIO(export_word(source, translations)))
        self.assertEqual(len(doc.tables[0].columns), 7)
        self.assertEqual(len(doc.tables[0].rows), len(source.units) + 3)
        for row in doc.tables[0].rows[3:]:
            self.assertTrue(row.cells[1].text.startswith("Përkthimi"))
        self.assertIn("ANNEX I", doc.tables[0].rows[-1].cells[1].text)

    def test_preamble_excluded_from_table_but_preserved_for_audit(self):
        src = prepare_toc("source.docx", as_docx(EN))
        contents = "\n".join(u.text for u in src.units)
        self.assertNotIn("The European Parliament", contents)
        self.assertEqual(src.excluded_preamble + "\n" + contents, EN)
        self.assertEqual(src.units[0].reference, "1.1")
        self.assertEqual(src.units[-1].reference, "ANNEX I")
        word = Document(BytesIO(export_word(src, output_language="en")))
        self.assertEqual(word.tables[0].rows[2].cells[0].text, "Article")
        self.assertNotIn("The European Parliament", "\n".join(
            row.cells[1].text for row in word.tables[0].rows[3:]
        ))

    def test_english_word_export_uses_original_language_without_ai(self):
        src = prepare_toc("source.docx", as_docx(EN))
        doc = Document(BytesIO(export_word(src, output_language="en")))
        table = doc.tables[0]
        self.assertEqual(len(table.columns), 7)
        self.assertEqual(len(table.rows), len(src.units) + 3)
        self.assertEqual(table.rows[2].cells[1].text, "Text of the EU provision")
        self.assertEqual(table.rows[2].cells[5].text, "Concordance")
        self.assertIn("Table of Concordance", doc.paragraphs[0].text)
        self.assertEqual(doc.paragraphs[1].text, "")
        self.assertIn("Article 1", table.rows[3].cells[1].text)
        self.assertNotIn("Përkthimi", table.rows[3].cells[1].text)
        for row in table.rows[3:]:
            self.assertTrue(all(
                not row.cells[i].text for i in range(2, 7)
            ))

    def test_albanian_to_english_requires_a_translation(self):
        src = prepare_toc("sq.docx", as_docx(SQ))
        with self.assertRaisesRegex(ValueError, "Përkthimi"):
            export_word(src, output_language="en")
        translations = {
            unit.reference: "English translation: " + unit.text
            for unit in src.units
        }
        exported = Document(BytesIO(
            export_word(src, translations, output_language="en")
        ))
        self.assertEqual(exported.tables[0].rows[2].cells[1].text, "Text of the EU provision")
        self.assertEqual(
            exported.tables[0].rows[3].cells[1].text,
            translations[src.units[0].reference],
        )

    def test_english_output_uses_english_article_and_annex_reference_labels(self):
        en = (
            "DIRECTIVE 2010/35/EU\n"
            "Article 1\nPurpose\n"
            "1. Member States shall adopt appropriate legal measures.\n"
            "Article 2\nDefinitions\n"
            "An unnumbered article shall still be included.\n"
            "ANNEX I\nTechnical provisions\n"
            "This Annex shall be part of this Directive."
        )
        source = prepare_toc("english_source.docx", as_docx(en))
        self.assertEqual(source.units[1].reference, "Neni 2")
        result = Document(BytesIO(export_word(source, output_language="en")))
        refs = [row.cells[0].text for row in result.tables[0].rows[3:]]
        self.assertEqual(refs, ["1.1", "Article 2", "ANNEX I"])
        self.assertIn("An unnumbered article", result.tables[0].rows[4].cells[1].text)

        # English template + translated Albanian annex gets an English ref.
        albanian = (
            "DIREKTIVA 2010/35/BE\n"
            "Neni 1\nQëllimi\n"
            "1. Shtetet Anëtare marrin masat e nevojshme sipas kësaj direktive.\n"
            "ANEKSI I\nDispozita teknike\n"
            "Kërkesat e këtij aneksi zbatohen nga autoritetet kompetente."
        )
        sq = prepare_toc("albanian_source.docx", as_docx(albanian))
        translated = {
            "1.1": (
                "Article 1\nPurpose\n"
                "1. Member States shall take necessary measures under this Directive."
            ),
            "ANEKSI I": (
                "ANNEX I\nTechnical provisions\n"
                "These requirements shall apply to competent authorities."
            ),
        }
        doc = Document(BytesIO(export_word(
            sq, translated, output_language="en"
        )))
        self.assertEqual(doc.tables[0].rows[-1].cells[0].text, "Annex I")

    def test_filenames_do_not_create_fake_eu_directive_numbers(self):
        self.assertEqual(
            directive_title("CELEX_public_act.docx", "Article 1\nPurpose"),
            "CELEX public act",
        )
        self.assertEqual(
            directive_title("a.docx", "DIRECTIVE 2010/35/EU\nArticle 1"),
            "DIRECTIVE 2010/35/EU",
        )

    def test_act_identity_does_not_pick_up_recital_citations(self):
        source = (
            "Official Journal of the European Union\n"
            "DIRECTIVE (EU) 2021/1883 OF THE EUROPEAN PARLIAMENT\n"
            "AND OF THE COUNCIL\n"
            "Having regard to the Treaty,\n"
            "Whereas:\n"
            "(1) Council Directive 2009/50/EC is repealed.\n"
            "Article 1\nPurpose\n"
        )
        self.assertEqual(
            directive_title("CELEX_32021L1883_EN_TXT.pdf", source),
            "DIRECTIVE (EU) 2021/1883",
        )
        self.assertEqual(
            directive_title("CELEX_32021L1883_EN_TXT.pdf",
                            "Whereas:\nDIRECTIVE 2009/50/EC\nArticle 1"),
            "CELEX 32021L1883 EN TXT",
        )
        self.assertEqual(
            directive_title("CELEX_32021L1883_EN_TXT.pdf",
                            "DIRECTIVE 2009/50/EC\nArticle 1"),
            "CELEX 32021L1883 EN TXT",
        )

    def test_regulations_and_decisions_use_opening_identifiers(self):
        self.assertEqual(
            directive_title("CELEX_32023R1804_EN_TXT.pdf",
                            "REGULATION (EU) 2023/1804\nWhereas:\n"
                            "Directive 2009/50/EC\nArticle 1"),
            "REGULATION (EU) 2023/1804",
        )
        self.assertEqual(
            directive_title("CELEX_32012D0773_EN_TXT.pdf",
                            "COUNCIL DECISION\nof 4 December 2012\n"
                            "(2012/773/EU)\nHaving regard to the Treaty\n"),
            "COUNCIL DECISION 2012/773/EU",
        )
        self.assertEqual(
            directive_title("CELEX_32009R1071_EN_TXT.pdf",
                            "REGULATION (EC) No 1071/2009\nArticle 1"),
            "REGULATION (EC) No 1071/2009",
        )
        self.assertEqual(
            directive_title("unknown.docx",
                            "DIRECTIVE OF THE COUNCIL\nWhereas:\n"
                            "DIRECTIVE 2009/50/EC\nArticle 1"),
            "unknown",
        )

    def test_only_one_upload_widget_and_one_click_translation(self):
        code = (ROOT / "pages" / "1_ToC_Builder.py").read_text(encoding="utf-8")
        self.assertEqual(code.count("st.file_uploader("), 1)
        self.assertNotIn("st.number_input(", code)
        self.assertEqual(code.count("st.selectbox("), 1)  # mixed-act selection only
        # Existing Word mode requests consent only before replacing existing assessments;
        # Basic generation retains the one-click translation workflow.
        self.assertNotIn("st.checkbox(", code[code.index("# The same full directive"):])
        self.assertNotIn("toc_existing_confirm_",code)
        self.assertIn("toc_existing_replace",code)
        self.assertNotIn("st.text_input(", code)
        self.assertIn("Krijo ToC në Word", code)
        self.assertIn("Shkarko ToC në Word", code)
        self.assertIn("st.rerun()", code)


if __name__ == "__main__":
    unittest.main()
