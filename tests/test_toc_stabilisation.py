"""Regression tests for the stabilisation of phases 1–3."""
import json
import unittest
from unittest.mock import Mock,patch
from toc_builder import Provision
from toc_analysis import Evidence,analyse_unit_structured,repair_albanian_pdf_spacing,_model
from toc_context import LegalTree,national_trees
from toc_retrieval import linked_evidence,LegalIndex
from toc_progressive import progressive_candidates
from toc_legal_rules import DecisionValidationError

def item(i,text,ref=None,act="Law A",source="a.pdf"):
    return Evidence("D1U"+str(i),act,ref or str(i),text,source)

class StabilisationTests(unittest.TestCase):
    def test_parent_context_survives_long_sibling_provisions(self):
        units=[Provision("7.1","The authority shall ensure that:"),
            Provision("7.1.a","The operator is certified."),
            Provision("7.1.b","Annual inspections are performed."),
            Provision("7.2","Other rules. "*2000)]
        ctx,complete=LegalTree(units).context(units[2],limit=200)
        self.assertTrue(complete)
        self.assertIn(units[0].text,ctx)
        self.assertNotIn(units[3].text,ctx)
        self.assertNotIn(units[2].text,ctx)

    def test_editorial_and_annex_parent_namespaces(self):
        units=[Provision("ANNEX I","Technical rules"),
            Provision("ANNEX I.2","Equipment requirements:"),
            Provision("ANNEX I.2.1","Pressure limit."),
            Provision("ANNEX I / Article 2","Separate article:"),
            Provision("ANNEX I / Article 2.1 [s2]","An obligation."),
            Provision("ANNEX II.2","Another annex.")]
        tree=LegalTree(units)
        self.assertEqual(tree.ancestors(units[2]),units[:2])
        self.assertEqual(tree.ancestors(units[4]),[units[0],units[3]])
        self.assertEqual(tree.ancestors(units[-1]),[])

    def test_cross_document_context_is_not_inherited(self):
        a=item(1,"Authority must ensure:","7.1")
        b=item(2,"Inspect annually.","7.1.a",act="Law B",source="b.pdf")
        trees=national_trees([a,b])
        self.assertEqual(trees[(b.act,b.source)].ancestors(b),[])

    def test_explicit_external_link_uses_named_act_not_same_number(self):
        a=item(1,"Kushtet sipas nenit 16 të ligjit nr. 32/2016.","1.1")
        wrong=item(2,"Other text.","16",act="Law A",source="a.pdf")
        correct=item(3,"Kushtet e certifikimit.","16.1",act="Ligj nr. 32/2016",source="b.pdf")
        self.assertEqual(list(linked_evidence(a,[a,wrong,correct])),[correct])
        ambiguous=item(4,"Other version.","16.1",act="Ligj nr. 32/2016",source="c.pdf")
        self.assertEqual(list(linked_evidence(a,[a,wrong,correct,ambiguous])),[])

    def test_progressive_screening_retains_late_evidence(self):
        evidence=[item(i,"Unrelated rule") for i in range(1,65)]
        evidence.append(item(99,"The report is published."))
        seen=set()
        def call(rules,context):
            rows=context["screening_candidates"]
            seen.update(r["id"] for r in rows)
            return {"screened":[{"id":r["id"],"relevant":r["id"]=="D1U99",
                "quote":r["text"] if r["id"]=="D1U99" else ""} for r in rows]}
        selected,complete,issue=progressive_candidates(evidence[:40],evidence,{},[],call)
        self.assertTrue(complete)
        self.assertEqual(seen|{e.id for e in evidence[:12]},{e.id for e in evidence})
        self.assertIn(evidence[-1],selected)
        self.assertEqual(issue,"")

    def test_missing_screened_id_fails_closed(self):
        evidence=[item(i,"Unrelated rule") for i in range(1,65)]
        with self.assertRaises(DecisionValidationError):
            progressive_candidates(evidence[:40],evidence,{},[],
                                    lambda *_:{"screened":[]})

    def test_large_corpus_p_requires_confirmation(self):
        source="The operator shall inspect and publish the report."
        evidence=[item(i,"Unrelated rule") for i in range(1,64)]
        evidence.append(item(99,"The operator shall inspect."))
        extraction={"requirements":[{"anchor":"inspect","kind":"obligation","description":"Inspection"},
                {"anchor":"publish the report","kind":"obligation","description":"Report publication"}]}
        def post(url,**kwargs):
            context=json.loads(kwargs["json"]["messages"][1]["content"])
            if "screening_candidates" in context:
                value={"screened":[{"id":r["id"],"relevant":r["id"]=="D1U99",
                      "quote":r["text"] if r["id"]=="D1U99" else ""}
                      for r in context["screening_candidates"]]}
            elif "candidates" not in context:
                value=extraction
            else:
                self.assertTrue(context["all_uploaded_units_screened"])
                self.assertFalse(context["all_uploaded_units_in_context"])
                self.assertIn("D1U99",{r["id"] for r in context["candidates"]})
                value={"assessments":[
                    {"id":"R1","outcome":"covered","evidence":[{"id":"D1U99","quote":"shall inspect"}],
                     "timing":"pre_accession","na_basis":"","reason":"Inspection covered."},
                    {"id":"R2","outcome":"absent","evidence":[],"timing":"pre_accession","na_basis":"",
                     "reason":"No report publication obligation."}],"complete":True,"issue":""}
            response=Mock(status_code=200)
            response.json.return_value={"result":{"response":json.dumps(value)}}
            return response
        with patch("toc_analysis.scan_text_fields",return_value=Mock(blocked=False)):
            for confirmed,expected in ((True,"P"),(False,"")):
                f=analyse_unit_structured(Provision("1.1",source),"",evidence,
                    account="test",token="test",scope="Legjislacioni në fuqi",
                    corpus_confirmed=confirmed,language="en",post=post)
                self.assertEqual(f.status,expected)

    def test_spacing_repair_is_narrow(self):
        self.assertEqual(repair_albanian_pdf_spacing("do të je në subjekt s iç përcaktohet në struktur ës s ë Qiellit"),
                         "do të jenë subjekt siç përcaktohet në strukturës së Qiellit")
        self.assertEqual(repair_albanian_pdf_spacing("je në zyrë; teksti i ligjit"),"je në zyrë; teksti i ligjit")

    def test_transient_api_response_retries_once(self):
        success=Mock(status_code=200)
        success.json.return_value={"result":{"response":'{"ok":true}'}}
        post=Mock(side_effect=[Mock(status_code=503),success])
        with patch("time.sleep"):
            self.assertEqual(_model([],"account","token",post),{"ok":True})
        self.assertEqual(post.call_count,2)

    def test_long_embedding_retains_all_fragments(self):
        items=[item(i,"Other provision") for i in range(1,43)]
        longtext="a"*8000+"Inspections"
        items.append(item(99,longtext))
        calls=[]
        def post(url,**kwargs):
            batch=kwargs["json"]["text"];calls.extend(batch)
            response=Mock(status_code=200)
            response.json.return_value={"result":{"data":[[1,0] if t=="Inspections" else [0,1] for t in batch]}}
            return response
        unit=Provision("1","Inspections")
        with patch("toc_retrieval.scan_text_fields",return_value=Mock(blocked=False)):
            index=LegalIndex(items).build_semantic([unit],account="a",token="t",post=post)
        self.assertEqual(len(index.vectors[items[-1].id]),2)
        self.assertEqual("".join(t for t in calls if t=="a"*8000 or t=="Inspections"),longtext+"Inspections")
        self.assertIn(items[-1],index.select(unit)[0])
