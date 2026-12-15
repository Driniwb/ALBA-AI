"""Synthetic ToC legal-quality and language-control regressions (offline)."""
from io import BytesIO
from pathlib import Path
import unittest

from docx import Document
from streamlit.testing.v1 import AppTest

from toc_builder import clean_eurlex_pdf_text, split_provisions
from toc_quality import TocQualityError, critical_translation_issues
from toc_workflow import export_word, prepare_toc

ROOT = Path(__file__).resolve().parents[1]


def as_docx(text):
    doc = Document()
    for line in text.split("\n"):
        doc.add_paragraph(line)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


class TocLegalQualityTests(unittest.TestCase):
    def test_output_language_is_visible_before_any_upload(self):
        app = AppTest.from_file(
            str(ROOT / "pages" / "1_ToC_Builder.py"), default_timeout=25
        ).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.radio), 2)
        self.assertEqual(app.radio[0].options, ["Shqip", "English"])
        self.assertEqual(app.radio[0].value, "Shqip")
        app.radio[0].set_value("English").run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.radio[0].value, "English")
        self.assertEqual(len(app.get("file_uploader")), 1)

    def test_full_analysis_upload_is_visible_before_eu_upload(self):
        app = AppTest.from_file(
            str(ROOT / "pages" / "1_ToC_Builder.py"), default_timeout=25
        ).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.get("file_uploader")), 1)
        app.radio(key="toc_work_mode").set_value("Full ToC").run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.get("file_uploader")), 2)
        self.assertEqual(len(app.radio), 3)
        app.radio(key="toc_work_mode").set_value("Analyse Existing ToC").run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.get("file_uploader")), 2)
        app.radio(key="toc_work_mode").set_value("Basic ToC").run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.get("file_uploader")), 1)

    def test_stale_analysis_module_is_reloaded_without_breaking_page(self):
        import toc_analysis_ui
        from unittest.mock import patch
        with patch.object(toc_analysis_ui, "render_analysis_inputs", None):
            app = AppTest.from_file(
                str(ROOT / "pages" / "1_ToC_Builder.py"), default_timeout=25
            ).run()
            self.assertEqual(len(app.exception), 0)
            app.radio(key="toc_work_mode").set_value("Full ToC").run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(app.get("file_uploader")), 2)

    def test_known_legal_translation_mistakes_are_blocked(self):
        problems = [
            ("General provisions", "Provizionet e përgjithshme"),
            ("DIRECTIVE", "DIRECTIVA"),
            ("Without prejudice", "Pa dëmtojnë"),
            ("Public order", "Politikën publike"),
            ("Dissuasive sanctions", "Sanksione të frikësimshme"),
            ("Seasonal workers", "Punëtorë sezonë"),
            ("Schengen acquis", "Akuzin Schengen"),
            ("Shall not confer rights", "Nuk fal të drejta"),
            ("Has not fulfilled the obligation", "Nuk ka përpunuar detyrimin"),
            ("HAVE ADOPTED THIS DIRECTIVE", "JANË MIRATUAR KËTO DIRECTIVË"),
        ]
        for source, output in problems:
            with self.subTest(output=output):
                self.assertTrue(
                    critical_translation_issues(source, output),
                    output,
                )
        self.assertEqual(
            critical_translation_issues(
                "Without prejudice to Article 1",
                "Pa cenuar nenin 1",
            ),
            [],
        )
        self.assertEqual(
            critical_translation_issues(
                "Rules on public policy", "Rregulla për politikën publike",
            ),
            [],
        )

    def test_reject_hangul_arabic_and_numeric_mismatch(self):
        self.assertTrue(critical_translation_issues(
            "Article 12 applies", "Neni 12 लागू",
        ))
        self.assertTrue(critical_translation_issues(
            "Article 12 applies", "Neni 12 잠시",
        ))
        self.assertTrue(critical_translation_issues(
            "Article 12 applies", "Neni 12 العربية",
        ))
        self.assertTrue(critical_translation_issues(
            "Article 12 applies", "Neni 13 zbatohet",
        ))

    def test_preamble_and_official_journal_furniture_do_not_enter_toc(self):
        source = (
            "DIRECTIVE (EU) 2025/999\n"
            "Recital referring to other legal acts.\n"
            "Article 1\n"
            "Contents page reference to an article.\n"
            "HAVE ADOPTED THIS DIRECTIVE:\n"
            "Article 1\n"
            "Purpose\n"
            "1. Member States shall introduce appropriate measures.\n"
            "Official Journal of the European Union\n"
            "02025L0999 — EN — 12.09.2025 — 000.001 — 1\n"
            "Article 2\n"
            "Requirements\n"
            "1. The competent authority shall apply this Directive.\n"
            "(1) OJ L 123, 12.12.2023, p. 5.\n"
        )
        cleaned, removed = clean_eurlex_pdf_text(source)
        self.assertEqual(len(removed), 3)
        self.assertNotIn("(1) OJ L 123", cleaned)  # complete OJ citation excluded
        parts = split_provisions(cleaned)
        self.assertEqual(
            [p.reference for p in parts],
            ["Introductory text / recitals", "Article 1", "Article 2"],
        )
        self.assertIn("HAVE ADOPTED", parts[0].text)
        self.assertFalse("Contents page" in parts[1].text)

    def test_word_export_blocks_defective_translation(self):
        text = (
            "DIRECTIVE (EU) 2025/999\n"
            "The European Parliament and the Council of the European Union.\n"
            "Article 1\nPurpose\n"
            "1. Member States shall implement the requirements in Article 2.\n"
        )
        prepared = prepare_toc("synthetic.docx", as_docx(text))
        self.assertEqual(prepared.units[0].reference, "1.1")
        with self.assertRaises(TocQualityError):
            export_word(
                prepared,
                {"1.1": "1. Punëtorë sezonë sipas nenit 3."},
                output_language="sq",
            )
        approved = {
            "1.1": "Neni 1\nQëllimi\n"
            "1. Shtetet Anëtare zbatojnë kërkesat e nenit 2."
        }
        word = Document(BytesIO(export_word(
            prepared, approved, output_language="sq",
        )))
        self.assertEqual(word.tables[0].rows[3].cells[0].text, "1.1")
        self.assertTrue(all(
            "The European Parliament" not in row.cells[1].text
            for row in word.tables[0].rows[3:]
        ))


if __name__ == "__main__":
    unittest.main()
