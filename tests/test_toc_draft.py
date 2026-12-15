"""Draft mode trades mandatory review for one source-bound model call."""
import unittest
from unittest.mock import patch
from io import BytesIO
from docx import Document
from toc_builder import Provision
from toc_analysis import Evidence,Finding,analyse_unit_draft,export_analysis
from toc_article_map import ArticleMap
from toc_ai_fallback import ProviderUnavailable
from toc_template import built_in_blank_toc,create_toc_using_template

class DraftTests(unittest.TestCase):
    def setUp(self):
        self.unit=Provision("1.1","The authority shall inspect annually.")
        self.e=Evidence("D1U1","Law 79/2021","4.1",
                         "The authority shall inspect.","law.pdf")
        self.evidence=[self.e]+[Evidence("D1U"+str(i+2),"Law 79/2021",str(i+10),
            "The authority manages travel documents.","law.pdf") for i in range(100)]
        self.mapping=ArticleMap([self.unit],self.evidence)
        self.kwargs=dict(account="a",token="t",scope="Legjislacioni në fuqi",
                         language="en",article_map=self.mapping)
    def test_single_call_and_partial_draft(self):
        cache={};audit={}
        payload={"ids":[self.e.id],"status":"P","comment":"Annual frequency not specified."}
        with patch("toc_analysis._model",return_value=payload) as model:
            f=analyse_unit_draft(self.unit,"",self.evidence,stage_cache=cache,audit=audit,**self.kwargs)
            self.assertEqual(analyse_unit_draft(self.unit,"",self.evidence,stage_cache=cache,**self.kwargs),f)
        self.assertEqual(model.call_count,1)
        self.assertEqual(f.status,"P")
        self.assertEqual(f.ids,(self.e.id,))
        self.assertFalse(f.requirements)
        self.assertEqual(audit["search_mode"],"draft")
    def test_missing_match_not_negative_after_targeted_search(self):
        with patch("toc_analysis._model",return_value={"ids":[],"status":"N","comment":"Not identified."}):
            f=analyse_unit_draft(self.unit,"",self.evidence,corpus_confirmed=True,**self.kwargs)
        self.assertEqual(f.status,"")
    def test_invalid_ids_stay_retryable(self):
        audit={}
        with patch("toc_analysis._model",return_value={"ids":["INVENTED"],"status":"F","comment":"—"}) as model:
            f=analyse_unit_draft(self.unit,"",self.evidence,audit=audit,**self.kwargs)
        self.assertEqual(model.call_count,1)
        self.assertEqual(f.status,"")
        self.assertTrue(audit["technical_retry"])
    def test_provider_failure_remains_resumable(self):
        with patch("toc_analysis._model",side_effect=ProviderUnavailable("Gemini","HTTP_503")):
            with self.assertRaises(ProviderUnavailable):
                analyse_unit_draft(self.unit,"",self.evidence,**self.kwargs)
    def test_draft_export_retains_source_integrity_and_label(self):
        blank=create_toc_using_template(built_in_blank_toc(language="en"),[self.unit],
                                        "Directive test",output_language="en")
        finding={"1.1":Finding((self.e.id,),"P","Annual frequency not specified.")}
        word=export_analysis(blank,[self.unit],finding,[self.e],scope="Legjislacioni në fuqi",
                             language="en",preliminary_draft=True)
        table=Document(BytesIO(word)).tables[0]
        self.assertIn("Preliminary draft",table.rows[0].cells[2].text)
        self.assertEqual(table.rows[3].cells[4].text,self.e.text)
        self.assertEqual(table.rows[3].cells[5].text,"P")
        with self.assertRaises(ValueError):
            export_analysis(blank,[self.unit],finding,[self.e],scope="Legjislacioni në fuqi",
                            language="en",strict_validation=True)
        with self.assertRaises(ValueError):
            export_analysis(blank,[self.unit],{"1.1":Finding(("INVENTED",),"F","—")},
                            [self.e],scope="Legjislacioni në fuqi",language="en",preliminary_draft=True)

if __name__=="__main__": unittest.main()
