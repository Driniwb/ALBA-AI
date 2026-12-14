"""Tests of phase 2 rules and production analysis (mocked AI responses)."""
import json
import unittest
from unittest.mock import Mock,patch
from toc_analysis import Evidence,analyse_unit_structured
from toc_builder import Provision
from toc_legal_rules import (
    DecisionValidationError,parse_requirements,parse_assessments,
    derive_decision,reconcile,
)

SOURCE="The authority shall inspect annually and publish a report."
NATIONAL="Autoriteti kryen inspektime çdo vit."
def requirements():
    return parse_requirements({"requirements":[
        {"anchor":"inspect annually","kind":"obligation","description":"Annual inspections"},
        {"anchor":"publish a report","kind":"obligation","description":"Publication of report"},
    ]},SOURCE)
def evidence():
    return [Evidence("D1U1","Law A","4.1",NATIONAL,"a.pdf"),
            Evidence("D2U1","Law B","6.1","Autoriteti publikon raportin.","b.pdf")]
def row(rid,outcome,ids=(),timing="pre_accession",basis="",reason="Specific legal reason."):
    return {"id":rid,"outcome":outcome,"evidence":[{"id":i,"quote":q} for i,q in ids],
            "timing":timing,"na_basis":basis,"reason":reason}
def payload(*rows,complete=True,issue=""):
    return {"assessments":list(rows),"complete":complete,"issue":issue}

class LegalRulesTests(unittest.TestCase):
    def test_exact_eu_anchor_required(self):
        with self.assertRaises(DecisionValidationError):
            parse_requirements({"requirements":[{"anchor":"inspect monthly","kind":"obligation","description":"Monthly inspections"}]},SOURCE)

    def test_all_requirements_must_be_assessed(self):
        with self.assertRaises(DecisionValidationError):
            parse_assessments(payload(row("R1","covered",[("D1U1",NATIONAL)])),
                              requirements(),evidence(),allow_gap=True)

    def test_no_fabricated_national_reference_or_quote(self):
        for hit in [("D9U1",NATIONAL),("D1U1","Invented text"),("D1U1","")]:
            with self.subTest(hit=hit),self.assertRaises(DecisionValidationError):
                parse_assessments(payload(row("R1","covered",[hit]),row("R2","absent")),
                                  requirements(),evidence(),allow_gap=True)

    def test_full_coverage_from_two_acts(self):
        a,c,i=parse_assessments(payload(row("R1","covered",[("D1U1",NATIONAL)]),
            row("R2","covered",[("D2U1","publikon raportin")])),
            requirements(),evidence(),allow_gap=True)
        d=derive_decision(a,complete=c,issue=i,language="en")
        self.assertEqual((d.status,d.ids,d.comment),("F",("D1U1","D2U1"),"—"))

    def test_partial_coverage_and_specific_comment(self):
        a,c,i=parse_assessments(payload(row("R1","covered",[("D1U1",NATIONAL)]),
            row("R2","absent",reason="Publication of the report is not required.")),
            requirements(),evidence(),allow_gap=True)
        d=derive_decision(a,complete=c,issue=i,language="en")
        self.assertEqual(d.status,"P")
        self.assertEqual(d.comment,"Publication of the report is not required.")

    def test_absence_in_complete_confirmed_corpus(self):
        a,c,i=parse_assessments(payload(row("R1","absent"),row("R2","absent")),
                                requirements(),evidence(),allow_gap=True)
        self.assertEqual(derive_decision(a,complete=c).status,"N")

    def test_incomplete_search_not_a_legal_gap(self):
        for outcome in ("partial","absent"):
            hits=[("D2U1","publikon raportin")] if outcome=="partial" else []
            a,c,i=parse_assessments(payload(row("R1","covered",[("D1U1",NATIONAL)]),
                row("R2",outcome,hits)),requirements(),evidence(),allow_gap=False)
            self.assertEqual(derive_decision(a,complete=c).status,"")

    def test_accession_alone_is_not_na(self):
        with self.assertRaises(DecisionValidationError):
            parse_assessments(payload(row("R1","not_applicable",timing="from_accession",
                basis="objective_scope"),row("R2","absent")),requirements(),evidence(),allow_gap=True)

    def test_eu_only_na_requires_institutional_kind(self):
        with self.assertRaises(DecisionValidationError):
            parse_assessments(payload(row("R1","not_applicable",basis="eu_only"),
                row("R2","absent")),requirements(),evidence(),allow_gap=True)

    def test_objectively_nonapplicable_institutional_rule(self):
        reqs=parse_requirements({"requirements":[{"anchor":"The Commission shall publish the decision.",
             "kind":"institutional","description":"Commission-only publication"}]},
             "The Commission shall publish the decision.")
        a,c,i=parse_assessments(payload(row("R1","not_applicable",timing="not_relevant",
            basis="eu_only",reason="Exclusive EU institutional function.")),reqs,evidence(),allow_gap=False)
        self.assertEqual(derive_decision(a,complete=c).status,"N/A")

    def test_optional_nonexercise_requires_evidence(self):
        reqs=parse_requirements({"requirements":[{"anchor":"may grant an exemption",
            "kind":"option","description":"Optional exemption"}]},"The State may grant an exemption.")
        with self.assertRaises(DecisionValidationError):
            parse_assessments(payload(row("R1","not_applicable",basis="optional_not_exercised")),
                              reqs,evidence(),allow_gap=True)

    def test_review_flags_omission_and_blocks_full_status(self):
        p=payload(row("R1","covered",[("D1U1",NATIONAL)]),
            row("R2","covered",[("D2U1","publikon raportin")]))
        a,c,i=parse_assessments(p,requirements(),evidence(),allow_gap=True)
        b,bc,bi=parse_assessments({**p,"complete":False,"issue":"Reporting conditions require review."},
                                  requirements(),evidence(),allow_gap=True)
        d=reconcile(a,b,first_complete=c,review_complete=bc,review_issue=bi,language="en")
        self.assertEqual(d.status,"")
        self.assertEqual(d.comment,"Reporting conditions require review.")

    def test_review_can_prune_redundant_evidence_not_add_unreviewed_ids(self):
        r2=row("R2","covered",[("D2U1","publikon raportin")])
        a,c,_=parse_assessments(payload(row("R1","covered",[("D1U1",NATIONAL),
            ("D2U1","publikon raportin")]),r2),requirements(),evidence(),allow_gap=True)
        b,bc,_=parse_assessments(payload(row("R1","covered",[("D1U1",NATIONAL)]),r2),
                                  requirements(),evidence(),allow_gap=True)
        self.assertEqual(reconcile(a,b,first_complete=c,review_complete=bc).status,"F")
        self.assertEqual(reconcile(b,a,first_complete=bc,review_complete=c).status,"")

    def test_production_workflow_derives_p_not_model_status(self):
        extraction={"requirements":[{"anchor":r.anchor,"kind":r.kind,
             "description":r.description} for r in requirements()]}
        assessed=payload(row("R1","covered",[("D1U1",NATIONAL)]),
            row("R2","absent",reason="No publication requirement."))
        answers=iter([extraction,assessed,assessed])
        def post(url,**kwargs):
            messages=kwargs["json"]["messages"]
            context=json.loads(messages[1]["content"])
            self.assertEqual(context["eu_source"],SOURCE)
            self.assertNotIn("status",context)
            response=Mock(status_code=200)
            response.json.return_value={"result":{"response":json.dumps(next(answers))}}
            return response
        with patch("toc_analysis.scan_text_fields",return_value=Mock(blocked=False)):
            finding=analyse_unit_structured(Provision("1.1",SOURCE),"",evidence(),
                account="test",token="test",scope="Legjislacioni në fuqi",
                language="en",corpus_confirmed=True,post=post)
        self.assertEqual(finding.status,"P")
        self.assertEqual(finding.ids,("D1U1",))
        self.assertEqual(len(finding.requirements),2)

    def test_malformed_model_output_cannot_become_f(self):
        response=Mock(status_code=200)
        response.json.return_value={"result":{"response":json.dumps({"status":"F"})}}
        with patch("toc_analysis.scan_text_fields",return_value=Mock(blocked=False)):
            finding=analyse_unit_structured(Provision("1.1",SOURCE),"",evidence(),
                account="test",token="test",scope="Legjislacioni në fuqi",
                post=Mock(return_value=response))
        self.assertEqual(finding.status,"")
        self.assertEqual(finding.ids,())

if __name__=="__main__":
    unittest.main()
