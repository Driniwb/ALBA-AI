"""Phase 7 offline tests: no live model calls or changes to source evidence."""
import json
import unittest
from dataclasses import asdict
from io import BytesIO
from unittest.mock import patch
from docx import Document
from toc_builder import Provision
from toc_analysis import Evidence,Finding
from toc_legal_rules import Requirement,Assessment
from toc_legislative_drafting import (collect_gaps,parse_proposals,parse_reviews,
    hypothetical_text,overlapping_targets,draft_row)
from toc_drafting_report import export_drafting_report

class LegislativeDraftingTests(unittest.TestCase):
    def setUp(self):
        self.unit=Provision("4.1","The authority shall inspect annually and publish the report.")
        self.e=Evidence("D1U1","Ligj nr. 1, datë 01.01.2020","5.1",
                        "Autoriteti kryen inspektime çdo vit.","law.docx")
        self.covered=Assessment(Requirement("R1","inspect annually","obligation","Inspektimi vjetor"),
            "covered",((self.e.id,"kryen inspektime çdo vit"),),"pre_accession","","Kërkesa mbulohet.")
        self.absent=Assessment(Requirement("R2","publish the report","obligation","Publikimi i raportit"),
            "absent",(),"pre_accession","","Mungon detyrimi për publikimin e raportit.")
        self.finding=Finding((self.e.id,),"P",self.absent.reason,(self.covered,self.absent))
        self.findings={self.unit.reference:self.finding}
        self.audit={"status":"P","corpus_confirmed":True,"screen_complete":True,
            "uploaded_count":1,"initial":{"complete":True},"review":{"complete":True},
            "reconciled":[asdict(a) for a in self.finding.requirements],
            "initial_candidate_ids":[self.e.id],"screening_batches":[],"candidate_ids":[self.e.id]}
        self.audits={self.unit.reference:self.audit}
        self.gaps=collect_gaps([self.unit],self.findings,[self.e],self.audits,confirmed=True)
        self.gap=self.gaps[0]
        self.payload={"proposals":[{"gap_id":self.gap.id,"mode":"insert_after",
            "target_id":self.e.id,"original":self.e.text,
            "proposed_text":"Autoriteti publikon raportin e inspektimeve.",
            "rationale":"Plotëson detyrimin për publikim.",
            "dependencies":"Verifikohet kompetenca dhe koherenca me aktet e tjera."}]}
        self.review={"reviews":[{"gap_id":self.gap.id,"outcome":"addresses",
            "reason":"Detyrimi për publikim është shprehur.",
            "risks":"Kërkohet kontroll i ekspertit."}]}

    def test_only_missing_requirement_becomes_gap(self):
        self.assertEqual(len(self.gaps),1)
        self.assertEqual(self.gap.requirement_id,"R2")
        self.assertEqual(self.gap.anchor,"publish the report")
        self.assertEqual(self.gap.outcome,"absent")

    def test_no_drafting_without_confirmed_corpus_or_complete_audit(self):
        with self.assertRaises(ValueError):
            collect_gaps([self.unit],self.findings,[self.e],self.audits,confirmed=False)
        with self.assertRaises(ValueError):
            collect_gaps([self.unit],self.findings,[self.e],{},confirmed=True)
        for bad in ({**self.audit,"screen_complete":False},
                    {**self.audit,"initial_candidate_ids":[]},
                    {**self.audit,"reconciled":[]},
                    {**self.audit,"review":{"complete":False}}):
            with self.assertRaises(ValueError):
                collect_gaps([self.unit],self.findings,[self.e],{self.unit.reference:bad},confirmed=True)

    def test_pending_row_blocks_drafting(self):
        with self.assertRaises(ValueError):
            collect_gaps([self.unit,Provision("4.2","Other requirement.")],
                         self.findings,[self.e],self.audits,confirmed=True)

    def test_unresolved_row_is_not_a_gap(self):
        gaps=collect_gaps([self.unit],{self.unit.reference:Finding((),"","Kërkon verifikim.")},
                          [self.e],{},confirmed=True)
        self.assertEqual(gaps,[])

    def test_reject_invented_target_or_anchor(self):
        for changes in ({"target_id":"D99U1"},{"original":"Tekst i shpikur."},
                        {"mode":"replace","proposed_text":self.e.text}):
            with self.assertRaises(ValueError):
                parse_proposals({"proposals":[{**self.payload["proposals"][0],**changes}]},
                                self.gaps,[self.e])

    def test_hypothesis_preserves_baseline(self):
        ps=parse_proposals(self.payload,self.gaps,[self.e])
        result=hypothetical_text(ps,[self.e])
        self.assertEqual(result[0]["hypothetical_text"],self.e.text+"\n"+ps[0].proposed_text)
        self.assertEqual(self.e.text,"Autoriteti kryen inspektime çdo vit.")
        self.assertEqual(self.finding.status,"P")

    def test_manual_review_cannot_be_promoted(self):
        p={**self.payload["proposals"][0],"mode":"manual_review","target_id":"",
           "original":"","proposed_text":"","rationale":"Kompetenca nuk është përcaktuar."}
        proposals=parse_proposals({"proposals":[p]},self.gaps,[self.e])
        self.assertEqual(hypothetical_text(proposals,[self.e]),[])
        with self.assertRaises(ValueError):
            parse_reviews(self.review,proposals)

    def test_overlapping_targets_not_applied_together(self):
        from dataclasses import replace
        p=parse_proposals(self.payload,self.gaps,[self.e])[0]
        p2=replace(p,gap_id="G2.R1")
        self.assertEqual(overlapping_targets([p,p2]),{p.gap_id,p2.gap_id})
        self.assertEqual(hypothetical_text([p,p2],[self.e]),[])

    def test_drafting_uses_hypothetical_text_and_keeps_original_status(self):
        with patch("toc_legislative_drafting._model",side_effect=[self.payload,self.review]) as model:
            ps,rs=draft_row(self.unit,self.gaps,self.finding,[self.e],self.audit,
                eu_title="Directive test",scope="Legjislacioni në fuqi",
                account="test",token="test")
        self.assertEqual(model.call_count,2)
        review_input=json.loads(model.call_args_list[1].args[0][1]["content"])
        self.assertIn(ps[0].proposed_text,review_input["hypothetical_texts"][0]["hypothetical_text"])
        self.assertEqual(rs[0].outcome,"addresses")
        self.assertEqual(self.finding.status,"P")

    def test_separate_word_report_contains_anchor_and_proposal(self):
        ps=parse_proposals(self.payload,self.gaps,[self.e])
        rs=parse_reviews(self.review,ps)
        data=export_drafting_report("Directive test","Legjislacioni në fuqi",
            self.gaps,{self.unit.reference:(ps,rs)},[self.e],self.findings)
        text="\n".join(p.text for p in Document(BytesIO(data)).paragraphs)
        self.assertIn("publish the report",text)
        self.assertIn(self.e.text,text)
        self.assertIn(ps[0].proposed_text,text)
        self.assertIn("P 1",text)
        self.assertIn("Klasifikimi i ToC-së bazë mbetet i pandryshuar.",text)

if __name__=="__main__":unittest.main()
