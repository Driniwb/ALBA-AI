"""Offline regression cases for EUR-Lex-like PDF imports in ALBA 1.

Synthetic PDFs are produced in memory. The user's actual PDF was not supplied
with the screenshots; these tests do not claim to verify that exact file.
"""
from io import BytesIO
import unittest

from docx import Document
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from toc_builder import ARTICLE_HEADING, ANNEX_HEADING, restore_pdf_split_headings
from toc_workflow import TocImportError, export_word, prepare_toc


def synthetic_pdf(lines: list[str]) -> bytes:
    out = BytesIO()
    pdf = canvas.Canvas(out)
    y = 780
    for text in lines:
        if y < 80:
            pdf.showPage()
            y = 780
        pdf.drawString(52, y, text)
        y -= 22
    pdf.save()
    return out.getvalue()


def synthetic_docx(text: str) -> bytes:
    doc = Document()
    for line in text.split("\n"):
        doc.add_paragraph(line)
    data = BytesIO()
    doc.save(data)
    return data.getvalue()


class EurlexPdfImportTests(unittest.TestCase):
    def test_pdf_split_headings_and_inline_titles_produce_english_toc(self):
        source = synthetic_pdf([
            "DIRECTIVE (EU) 2025/1234",
            "This is a synthetic recital with no legal effect.",
            "The European Parliament and the Council of the European Union",
            "Article",
            "1",
            "Purpose and scope",
            "1. This Directive requires Member States to adopt suitable measures.",
            "2. The competent authority shall ensure compliance with this Directive.",
            "Article 2 - Definitions",
            "For the purposes of this Directive, competent authority means a body.",
            "ANNEX I - Technical requirements",
            "The requirements of this Annex shall apply to Member States.",
        ])
        prepared = prepare_toc("CELEX_32025L1234_EN_TXT.pdf", source)
        self.assertEqual(prepared.language, "en")
        self.assertIn("synthetic recital", prepared.excluded_preamble)
        self.assertFalse(any(
            "synthetic recital" in unit.text for unit in prepared.units
        ))
        refs = [u.reference for u in prepared.units]
        self.assertEqual(refs, ["1.1", "1.2", "Neni 2", "ANNEX I - Technical requirements"])
        self.assertTrue(any("heading" in w.lower() for w in prepared.warnings))
        result = Document(BytesIO(export_word(prepared, output_language="en")))
        self.assertEqual(len(result.tables[0].columns), 7)
        cells = result.tables[0].rows[3:]
        self.assertEqual(len(cells), len(prepared.units))
        self.assertEqual(cells[0].cells[0].text, "1.1")
        self.assertTrue(all(
            "synthetic recital" not in row.cells[1].text
            for row in cells
        ))
        self.assertIn("Member States", cells[0].cells[1].text)

    def test_full_heading_detection_never_mistakes_prose_reference(self):
        self.assertTrue(ARTICLE_HEADING.fullmatch("Article 15 - Scope of application"))
        self.assertTrue(ARTICLE_HEADING.fullmatch("Article 15: Scope"))
        self.assertTrue(ANNEX_HEADING.fullmatch("ANNEX II — Technical details"))
        self.assertFalse(ARTICLE_HEADING.fullmatch(
            "Article 15 of Directive (EU) 2025/1234"
        ))
        self.assertFalse(ANNEX_HEADING.fullmatch(
            "ANNEX II of this Directive"
        ))
        changed, cleaned = restore_pdf_split_headings(
            "Article\n5\nPurpose\nANNEX\nII\nDetails"
        )
        self.assertTrue(cleaned)
        self.assertIn("Article 5", changed)
        self.assertIn("ANNEX II", changed)

    def test_non_article_pdf_explains_missing_operational_articles(self):
        pdf = synthetic_pdf([
            "OFFICIAL JOURNAL EXCERPT",
            "Article 1 of Directive 2010/35/EU is cited in the recitals.",
            "The European Parliament and the Council shall act accordingly.",
        ])
        with self.assertRaises(TocImportError) as ctx:
            prepare_toc("journal.pdf", pdf)
        self.assertEqual(ctx.exception.code, "article_not_found")
        self.assertIn("no standalone Article headings", str(ctx.exception))

    def test_duplicate_article_references_fail_with_precise_reason(self):
        word = synthetic_docx(
            "DIRECTIVE 2025/1234\nArticle 1\n"
            "1. The Member States shall act.\n"
            "Article 1\n1. The authority shall report."
        )
        with self.assertRaises(TocImportError) as ctx:
            prepare_toc("duplicate.docx", word)
        self.assertEqual(ctx.exception.code, "duplicate_references")
        self.assertNotIn("The Member States shall act", str(ctx.exception))

    def test_genuinely_blank_pdf_spacer_page_is_accepted(self):
        first = synthetic_pdf([
            "DIRECTIVE (EU) 2025/1001",
            "The European Parliament and Council shall adopt these requirements.",
            "Article 1", "Purpose", "1. Member States shall apply this Directive.",
        ])
        second = synthetic_pdf([
            "Article 2", "Scope", "1. The competent authority shall act.",
        ])
        writer = PdfWriter()
        writer.add_page(PdfReader(BytesIO(first)).pages[0])
        writer.add_blank_page(width=595, height=842)
        writer.add_page(PdfReader(BytesIO(second)).pages[0])
        out = BytesIO()
        writer.write(out)
        prepared = prepare_toc("directive_with_blank_page.pdf", out.getvalue())
        self.assertEqual(prepared.language, "en")
        self.assertIn("1.1", [unit.reference for unit in prepared.units])
        self.assertIn("2.1", [unit.reference for unit in prepared.units])
        self.assertTrue(any("no extractable text" in str(note)
                            for note in prepared.warnings))

    def test_unreadable_vector_only_annex_page_is_not_silently_omitted(self):
        first = synthetic_pdf([
            "DIRECTIVE (EU) 2025/1001",
            "The European Parliament and Council shall adopt these requirements.",
            "Article 1", "Purpose", "1. Member States shall act.",
        ])
        graphic = BytesIO()
        drawing = canvas.Canvas(graphic)
        drawing.rect(40, 40, 100, 150, fill=0, stroke=1)
        drawing.showPage()
        drawing.save()
        writer = PdfWriter()
        writer.add_page(PdfReader(BytesIO(first)).pages[0])
        writer.add_page(PdfReader(BytesIO(graphic.getvalue())).pages[0])
        out = BytesIO()
        writer.write(out)
        with self.assertRaises(TocImportError) as caught:
            prepare_toc("directive_with_unreadable_annex.pdf", out.getvalue())
        self.assertEqual(caught.exception.code, "pdf_unreadable_pages")
        self.assertIn("silently omit", str(caught.exception))

    def test_scanned_or_unreadable_pdf_has_separate_safe_diagnostics(self):
        out = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        writer.write(out)
        with self.assertRaises(TocImportError) as ctx:
            prepare_toc("scanned.pdf", out.getvalue())
        self.assertEqual(ctx.exception.code, "pdf_scanned")

        with self.assertRaises(TocImportError) as ctx:
            prepare_toc("invalid.pdf", b"%PDF not a real PDF")
        self.assertEqual(ctx.exception.code, "pdf_read")

    def test_page_exposes_safe_import_errors_without_leaking_source_text(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1] / "pages"
               / "1_ToC_Builder.py").read_text(encoding="utf-8")
        self.assertIn("except TocImportError as exc:", src)
        self.assertIn("st.error(str(exc))", src)


if __name__ == "__main__":
    unittest.main()
