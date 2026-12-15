"""Quota-efficient article mapping and unchanged source-bound legal validation."""
import unittest
from unittest.mock import patch
from toc_builder import Provision
from toc_analysis import Evidence,analyse_unit_structured
from toc_article_map import ArticleMap,MAX_ROW_CANDIDATES,article_key
from toc_legal_rules import parse_requirements,parse_assessments,DecisionValidationError

def assessment(eid,quote,outcome="covered"):
    return {"assessments":[{"id":"R1","outcome":outcome,
        "evidence":[{"id":eid,"quote":quote}] if eid else [],
        "timing":"pre_accession","na_basis":"","reason":"Specific legal reason."}],
        "complete":True,"issue":""}

class ArticleMapTests(unittest.TestCase):
    def setUp(self):
        self.unit=Provision("3.b","Seasonal worker means a worker who stays temporarily.")
        self.second=Provision("3.c","Seasonal activity means an activity dependent on the seasons.")
        self.national=Evidence("D1U1","Law 79/2021","3.35",
            "Punëtor sezonal është një punëtor që qëndron përkohësisht.","law.pdf")
        self.evidence=[self.national]+[Evidence("D1U"+str(i+2),"Law 79/2021",str(i+10),
            "Autoriteti administron dokumentet e udhëtimit.","law.pdf") for i in range(100)]
        self.mapping=ArticleMap([self.unit,self.second],self.evidence)
        self.extraction={"requirements":[{"anchor":"Seasonal worker means a worker who stays temporarily.",
                             "kind":"definition","description":"Definition of seasonal worker"}]}
    def test_local_map_bounds_and_article_reuse(self):
        selected,complete=self.mapping.candidates(self.unit)
        self.assertFalse(complete)
        self.assertLessEqual(len(selected),MAX_ROW_CANDIDATES)
        self.assertIn(self.national,selected)
        self.assertEqual(len(self.mapping.groups),1)
        self.assertEqual(article_key("3.b"),article_key("3.1, nënpar. 2"))
    def test_targeted_three_calls_positive_evidence(self):
        good=assessment(self.national.id,self.national.text)
        audit={}
        with patch("toc_analysis._model",side_effect=[self.extraction,good,good]) as model:
            f=analyse_unit_structured(self.unit,"",self.evidence,account="a",token="t",
                scope="Legjislacioni në fuqi",language="en",article_map=self.mapping,
                exhaustive=False,audit=audit)
        self.assertEqual(model.call_count,3)
        self.assertEqual(f.status,"F")
        self.assertEqual(f.ids,(self.national.id,))
        self.assertFalse(audit["screen_complete"])
        self.assertEqual(audit["screen_limit"],"targeted_search")
    def test_no_negative_conclusion_from_targeted_search(self):
        bad=assessment("","","absent")
        with patch("toc_analysis._model",side_effect=[self.extraction,bad,bad]):
            f=analyse_unit_structured(self.unit,"",self.evidence,account="a",token="t",
                scope="Legjislacioni në fuqi",language="en",article_map=self.mapping,
                exhaustive=False,corpus_confirmed=True)
        self.assertEqual(f.status,"")
    def test_immutable_source_id_avoids_transcription_error(self):
        source="Neni 1\n1. Kjo direktivë përcakton kushtet e hyrjes."
        payload={"requirements":[{"source_id":"EU1","kind":"scope","description":"Kushtet e hyrjes"}]}
        reqs=parse_requirements(payload,source,allow_source_id=True)
        self.assertEqual(reqs[0].anchor,source)
        with self.assertRaises(DecisionValidationError):
            parse_requirements(payload,source)
        payload["requirements"][0]["source_id"]="EU2"
        with self.assertRaises(DecisionValidationError):
            parse_requirements(payload,source,allow_source_id=True)

    def test_production_extraction_with_source_id(self):
        extraction={"requirements":[{"source_id":"EU1","kind":"definition",
                                     "description":"Definition of seasonal worker"}]}
        good=assessment(self.national.id,self.national.text)
        with patch("toc_analysis._model",side_effect=[extraction,good,good]) as model:
            finding=analyse_unit_structured(self.unit,"",self.evidence,account="a",token="t",
                scope="Legjislacioni në fuqi",language="en",article_map=self.mapping,exhaustive=False)
        self.assertEqual(model.call_count,3)
        self.assertEqual(finding.status,"F")
        self.assertEqual(finding.requirements[0].requirement.anchor,self.unit.text)

    def test_production_id_only_national_evidence(self):
        extraction={"requirements":[{"source_id":"EU1","kind":"definition",
                                     "description":"Definition of seasonal worker"}]}
        good=assessment(self.national.id,self.national.text)
        good["assessments"][0]["evidence"]=[{"id":self.national.id}]
        with patch("toc_analysis._model",side_effect=[extraction,good,good]) as model:
            finding=analyse_unit_structured(self.unit,"",self.evidence,account="a",token="t",
                scope="Legjislacioni në fuqi",language="en",article_map=self.mapping,exhaustive=False)
        self.assertEqual(model.call_count,3)
        self.assertEqual(finding.status,"F")
        self.assertEqual(finding.requirements[0].evidence,((self.national.id,self.national.text),))
        reqs=parse_requirements(extraction,self.unit.text,allow_source_id=True)
        with self.assertRaises(DecisionValidationError):
            parse_assessments(good,reqs,[self.national],allow_gap=False)
        good["assessments"][0]["evidence"]=[{"id":"UNKNOWN"}]
        with self.assertRaises(DecisionValidationError):
            parse_assessments(good,reqs,[self.national],allow_gap=False,allow_source_ids=True)
        good["assessments"][0]["evidence"]=[{"id":self.national.id,"quote":"invented law"}]
        with self.assertRaises(DecisionValidationError):
            parse_assessments(good,reqs,[self.national],allow_gap=False,allow_source_ids=True)

    def test_unique_whitespace_layout_recovers_original_quote(self):
        rows={"requirements":[{"anchor":"The authority shall inspect.",
                   "kind":"obligation","description":"Inspection"}]}
        self.assertEqual(parse_requirements(rows,"The authority\nshall inspect.")[0].anchor,
                         "The authority\nshall inspect.")
        with self.assertRaises(DecisionValidationError):
            parse_requirements(rows,"The authority\nshall inspect monthly.")
    def test_ambiguous_whitespace_match_rejected(self):
        rows={"requirements":[{"anchor":"The authority shall inspect.",
                   "kind":"obligation","description":"Inspection"}]}
        with self.assertRaises(DecisionValidationError):
            parse_requirements(rows,"The authority\nshall inspect.\nThe authority  shall inspect.")
if __name__=="__main__":unittest.main()
