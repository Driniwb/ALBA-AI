"""Regression tests for user-facing ToC processing diagnostics."""
import unittest
from io import BytesIO
from unittest.mock import Mock
from docx import Document
from toc_builder import Provision
from toc_template import built_in_blank_toc,create_toc_using_template
from toc_bilingual import translate_reviewed
from toc_quality import TocQualityError
from ui_copy import toc_stage_error
from toc_ai_fallback import ProviderUnavailable

class TocDiagnosticTests(unittest.TestCase):
    def test_model_no_text_is_not_document_import_error(self):
        message=toc_stage_error(ValueError("Modeli nuk ktheu tekst përkthimi."),
                                "translation","2.1")
        self.assertIn("2.1",message)
        self.assertIn("Modeli nuk ktheu tekst",message)
        self.assertNotIn("file type",message)

    def test_unknown_exception_never_exposes_private_payload(self):
        message=toc_stage_error(ValueError("Bearer SECRET; private payload"),"translation","2.1")
        self.assertIn("2.1",message)
        self.assertNotIn("SECRET",message)
        self.assertNotIn("private payload",message)

    def test_provider_error_preserved(self):
        self.assertIn("3036",toc_stage_error(ProviderUnavailable("Cloudflare","3036"),"translation","2.1"))

    def test_long_official_title_is_not_truncated(self):
        title="REGULATION (EU) 2024/1234 "+("on the requirements for transport services and the applicable rules "*5)
        doc=Document(BytesIO(create_toc_using_template(built_in_blank_toc(language="en"),
                    [Provision("1","The authority shall inspect.")],title,output_language="en")))
        self.assertEqual(doc.tables[0].rows[0].cells[0].text,title)

    def test_unreadable_review_stays_blocked_and_identifies_reference(self):
        good=Mock(status_code=200)
        good.json.return_value={"result":{"response":"Autoriteti kryen kontrolle."}}
        empty=Mock(status_code=200)
        empty.json.return_value={"result":{}}
        post=Mock(side_effect=[good,empty,good,empty])
        with self.assertRaises(TocQualityError) as ctx:
            translate_reviewed(Provision("2.1","The authority shall inspect."),"a","t",post=post)
        self.assertIn("2.1",str(ctx.exception))
        self.assertIn("Kontrolli dygjuhësh",str(ctx.exception))
        self.assertEqual(post.call_count,4)

if __name__=="__main__":unittest.main()
