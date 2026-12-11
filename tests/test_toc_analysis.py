"""Offline tests for evidence-bound concordance; no live model calls."""
from io import BytesIO
import unittest
from docx import Document
from toc_builder import Provision
from toc_template import built_in_blank_toc, create_toc_using_template
from toc_analysis import Evidence, Finding, validate_finding, export_analysis, candidates_for, analyse_unit

class TocAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.units=[Provision("1.1","Article 1\n1. Member States shall act."),
                    Provision("2.1","Article 2\n1. Member States shall report.")]
        self.evidence=[
            Evidence("D1U1","Law A","1.1","Neni 1\n1. Autoriteti vepron.","a.docx"),
            Evidence("D2U1","Law B","3.1","Neni 3\n1. Autoriteti raporton.","b.docx")]

    def test_model_cannot_supply_nonexistent_reference_or_text(self):
        with self.assertRaises(ValueError):
            validate_finding({"ids":["D99U1"],"status":"F","comment":"—"},self.evidence,allow_negative=True)
        with self.assertRaises(ValueError):
            validate_finding({"ids":[],"status":"F","comment":"—"},self.evidence,allow_negative=True)
        with self.assertRaises(ValueError):
            validate_finding({"ids":["D1U1"],"status":"F","comment":"—","text":"invented"},self.evidence,allow_negative=True)

    def test_no_negative_classification_without_complete_evidence(self):
        f=validate_finding({"ids":[],"status":"N","comment":"Reporting requirement absent."},self.evidence,allow_negative=False)
        self.assertEqual(f.status,"")
        with self.assertRaises(ValueError):
            validate_finding({"ids":[],"status":"N/A","comment":"—"},self.evidence,allow_negative=True)

    def test_complete_word_keeps_original_eu_and_national_text(self):
        blank=create_toc_using_template(built_in_blank_toc(),self.units,"Directive test")
        result=export_analysis(blank,self.units,{"1.1":Finding(("D1U1","D2U1"),"F","—")},
            self.evidence,scope="Legjislacioni në fuqi",language="sq")
        table=Document(BytesIO(result)).tables[0]
        self.assertEqual(len(table.columns),7)
        self.assertEqual(table.rows[3].cells[1].text,self.units[0].text)
        self.assertEqual(table.rows[3].cells[2].text,"Law A\n\nLaw B")
        self.assertEqual(table.rows[3].cells[3].text,"1.1\n\n3.1")
        self.assertEqual(table.rows[3].cells[4].text,"\n\n".join(e.text for e in self.evidence))
        self.assertEqual(table.rows[3].cells[5].text,"F")
        self.assertEqual(table.rows[4].cells[5].text,"")
        self.assertIn("verifikim",table.rows[4].cells[6].text)

    def test_candidate_limit_is_not_complete_corpus(self):
        large=[Evidence(f"D1U{i}","Law","1",f"Provision {i}","file") for i in range(50)]
        selected,complete=candidates_for(self.units[0],"",large)
        self.assertFalse(complete)
        self.assertLess(len(selected),len(large))

    def test_disagreeing_review_is_unresolved(self):
        class Response:
            status_code=200
            def __init__(self, result): self.result=result
            def json(self): return {"result":{"response":self.result}}
        import json
        answers=iter([
            {"ids":["D1U1"],"status":"F","comment":"—"},
            {"ids":["D1U1"],"status":"P","comment":"Reporting is not covered."}])
        def post(*args,**kwargs):
            return Response(json.dumps(next(answers)))
        finding=analyse_unit(self.units[0],"",self.evidence,account="test",token="test",
            scope="Legjislacioni në fuqi",corpus_confirmed=True,post=post)
        self.assertEqual(finding.status,"")

if __name__=="__main__":
    unittest.main()
