"""Regression: separate Council Decision and attached draft decision in one OJ PDF.

The source structure mirrors public EUR-Lex 2012/773/EU but uses fully
synthetic text; no user upload is committed to GitHub.
"""
from io import BytesIO
import unittest

from docx import Document
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from toc_instruments import identify_pdf_instruments, extract_pdf_instrument
from toc_workflow import TocImportError, export_word, prepare_toc


def make_mixed_decisions() -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    first = [
        "COUNCIL DECISION",
        "of 6 December 2012",
        "(2012/773/EU)",
        "Position of the European Union on cooperation with Albania.",
        "Whereas:",
        "(1) The European Parliament and the Council have competence.",
        "HAS ADOPTED THIS DECISION:",
        "Article 1",
        "The position of the European Union shall be based on the attached draft.",
        "Article 2",
        "This Decision shall enter into force on the date of its adoption.",
    ]
    second = [
        "DRAFT",
        "DECISION No .../... OF THE EU-ALBANIA STABILISATION AND ASSOCIATION COUNCIL",
        "on social security coordination",
        "THE STABILISATION AND ASSOCIATION COUNCIL",
        "Whereas:",
        "(1) The Council of the European Union established a position.",
        "HAS ADOPTED THIS DECISION:",
        "PART I",
        "GENERAL PROVISIONS",
        "Article 1",
        "Definitions",
        "1. Member States shall ensure equal social security treatment.",
        "2. This Decision shall apply to relevant cases.",
        "Article 2",
        "Persons covered",
        "1. This Decision shall apply to Albanian workers and their families.",
        "ANNEX I",
        "Special non-contributory cash benefits",
        "ANNEX II",
        "Special rules applicable in Albania",
    ]
    for lines in (first, second):
        y = 782
        for line in lines:
            pdf.drawString(46, y, line)
            y -= 24
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class MultiInstrumentToCTests(unittest.TestCase):
    def setUp(self):
        self.pdf = make_mixed_decisions()
        self.filename = "CELEX_32012D0773_EN_TXT.pdf"

    def test_independently_numbered_instruments_are_detected(self):
        instruments = identify_pdf_instruments(self.filename, self.pdf)
        self.assertEqual([x.key for x in instruments],
                         ["council_decision", "attached_draft"])
        self.assertEqual([(x.first_page, x.final_page) for x in instruments],
                         [(0, 1), (1, 2)])
        self.assertFalse(instruments[0].is_draft)
        self.assertTrue(instruments[1].is_draft)
        self.assertIn("2012/773/EU", instruments[0].title)
        self.assertIn("DRAFT", instruments[1].title)

    def test_entire_pdf_rejected_with_explanation_not_duplicate_claim(self):
        with self.assertRaises(TocImportError) as trapped:
            prepare_toc(self.filename, self.pdf)
        self.assertEqual(trapped.exception.code, "multiple_instruments")
        self.assertIn("attached DRAFT", str(trapped.exception))
        self.assertNotIn("references repeat", str(trapped.exception))

    def test_main_decision_is_exportable_without_draft_provisions(self):
        main = identify_pdf_instruments(self.filename, self.pdf)[0]
        selected_bytes = extract_pdf_instrument(
            self.filename, self.pdf, main
        )
        self.assertEqual(len(PdfReader(BytesIO(selected_bytes)).pages), 1)
        prepared = prepare_toc(self.filename, selected_bytes)
        refs = [u.reference for u in prepared.units]
        self.assertEqual(refs, ["Neni 1", "Neni 2"])
        self.assertTrue(prepared.excluded_preamble)
        result = Document(BytesIO(export_word(
            prepared, output_language="en"
        )))
        cell_refs = [row.cells[0].text for row in result.tables[0].rows[3:]]
        self.assertEqual(cell_refs, ["Article 1", "Article 2"])
        self.assertNotIn("ALBANIA STABILISATION",
                         "\n".join(row.cells[1].text for row in result.tables[0].rows[3:]))

    def test_attached_draft_is_separate_and_annexes_preserved(self):
        draft = identify_pdf_instruments(self.filename, self.pdf)[1]
        selected_bytes = extract_pdf_instrument(
            self.filename, self.pdf, draft
        )
        self.assertEqual(len(PdfReader(BytesIO(selected_bytes)).pages), 1)
        prepared = prepare_toc(self.filename, selected_bytes)
        self.assertEqual(
            [u.reference for u in prepared.units],
            ["1.1", "1.2", "2.1", "ANNEX I", "ANNEX II"],
        )
        self.assertNotIn("Position of the European Union",
                         "\n".join(u.text for u in prepared.units))
        word = Document(BytesIO(export_word(
            prepared, output_language="en"
        )))
        self.assertEqual(len(word.tables[0].columns), 7)
        self.assertEqual(len(word.tables[0].rows), 8)
        self.assertEqual(word.tables[0].rows[-1].cells[0].text, "ANNEX II")

    def test_does_not_guess_mid_page_or_unrelated_draft(self):
        self.assertEqual(identify_pdf_instruments(
            "source.docx", self.pdf
        ), ())
        self.assertEqual(identify_pdf_instruments(
            self.filename, b"%PDF- invalid"
        ), ())
        fake = make_mixed_decisions().replace(
            b"no such raw text", b"no such replacement"
        )
        self.assertEqual(len(identify_pdf_instruments(self.filename, fake)), 2)
        with self.assertRaises(ValueError):
            extract_pdf_instrument(
                self.filename, self.pdf,
                # Reject arbitrary selection range and unrecognised label.
                type(identify_pdf_instruments(self.filename, self.pdf)[0])(
                    "council_decision", "fake", "fake", 0, 2
                ),
            )

    def test_ui_requires_explicit_instrument_selection(self):
        from pathlib import Path
        page = (Path(__file__).resolve().parents[1] /
                "pages" / "1_ToC_Builder.py").read_text(encoding="utf-8")
        self.assertIn("selected_key = st.selectbox(", page)
        self.assertIn('if not selected_key:', page)
        self.assertIn("chosen_instrument.is_draft", page)


if __name__ == "__main__":
    unittest.main()
