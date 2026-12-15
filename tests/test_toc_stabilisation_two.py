"""Second stabilisation regressions (no live service)."""
import unittest
from unittest.mock import Mock
from io import BytesIO
from docx import Document
from PIL import Image
from toc_bilingual import extra_issues,translate_reviewed,translate_selected
from toc_builder import Provision
from toc_analysis import Evidence
from toc_context import national_trees
from toc_workflow import localised_reference
from toc_validator import picture_fingerprints
from toc_benchmark import suggest_crosswalk
from toc_performance import RequestMetrics
from toc_progressive import compact_screening_payload,progressive_candidates
import json

class StabilisationTwoTests(unittest.TestCase):
    def test_number_swap_is_detected(self):
        self.assertTrue(extra_issues("Inspect every 2 years; renew every 5 years.",
                                    "Kontrollo çdo 5 vjet; rinovo çdo 2 vjet."))
        self.assertFalse(extra_issues("Inspect every 2 years; renew every 5 years.",
                                     "Kontrollo çdo 2 vjet; rinovo çdo 5 vjet."))
    def test_annex_labels_preserve_nested_numbering(self):
        self.assertEqual(localised_reference("SHTOJCA II.3.1","en"),"Annex II.3.1")
        self.assertEqual(localised_reference("ANNEX II / Article 3.1","sq"),"ANEKSI II / Neni 3.1")
    def test_national_translation_receives_parent_context(self):
        e=[Evidence("D1U1","Ligj A","1.1","Autoriteti siguron që:","a.pdf"),
           Evidence("D1U2","Ligj A","1.1.a","a) të kryhen kontrollet.","a.pdf")]
        translate=Mock(return_value=("a) checks are carried out.",[]))
        translate_selected(e,["D1U2"],{},{("Ligj A","a.pdf"):"sq"},
            target="en",account="a",token="t",translator=translate,trees=national_trees(e))
        self.assertIn(e[0].text,translate.call_args.kwargs["legal_context"])
    def test_translation_retry_receives_review_feedback(self):
        def response(value):
            r=Mock(status_code=200)
            r.json.return_value={"result":{"response":value}}
            return r
        post=Mock(side_effect=[response("Autoriteti mund të kryejë kontrolle."),
            response('{"accepted":false,"issues":["Permission replaces duty."]}'),
            response("Autoriteti kryen kontrolle."),response('{"accepted":true,"issues":[]}')])
        translate_reviewed(Provision("1","The authority shall perform checks."),"a","t",
                           post=post,legal_context="Article 1. General provisions.")
        self.assertIn("Permission replaces duty.",post.call_args_list[2].kwargs["json"]["messages"][1]["content"])
        self.assertIn("General provisions",post.call_args_list[0].kwargs["json"]["messages"][1]["content"])
    def test_picture_content_not_just_count(self):
        def cell(colour):
            d=Document();c=d.add_table(rows=1,cols=1).cell(0,0)
            stream=BytesIO();Image.new("RGB",(10,10),colour).save(stream,format="PNG")
            stream.seek(0);c.paragraphs[0].add_run().add_picture(stream)
            return c
        self.assertNotEqual(picture_fingerprints(cell("red")),picture_fingerprints(cell("blue")))
        self.assertEqual(picture_fingerprints(cell("red")),picture_fingerprints(cell("red")))
    def test_suggestions_never_confirm_duplicate_or_legal_scope(self):
        a={"sha256":"a","rows":[{"row":1,"eu_text":"A legal rule"},{"row":2,"eu_text":"Duplicate"},{"row":3,"eu_text":"Duplicate"}]}
        b={"sha256":"b","rows":[{"row":1,"eu_text":"Duplicate"},{"row":2,"eu_text":"A legal rule"}]}
        x=suggest_crosswalk(a,b)
        self.assertEqual(x["pairs"],[{"expert_row":1,"generated_row":2}])
        self.assertFalse(x["row_pairs_reviewed"])
        self.assertFalse(x["same_legal_scope_and_versions_confirmed"])
    def test_metrics_count_failures_without_payload(self):
        post=Mock(side_effect=[Mock(status_code=200),Mock(status_code=429),RuntimeError("temporary")])
        m=RequestMetrics(post)
        m("url");m("url")
        with self.assertRaises(RuntimeError):m("url")
        self.assertEqual(m.snapshot()["requests"],3)
        self.assertEqual(m.snapshot()["errors"],2)

    def test_shared_parent_payload_preserves_each_link_and_text(self):
        p={"id":"D1U1","reference":"1","text":"Parent rule "*200}
        rows=[{"id":"D1U"+str(i),"act":"Law","reference":"1."+str(i),
               "text":"Child rule","parent_context":[p]} for i in range(2,12)]
        x=compact_screening_payload(rows)
        self.assertEqual(x["screening_parent_context"],[p])
        self.assertEqual([r["parent_ids"] for r in x["screening_candidates"]],[[p["id"]]]*10)
        self.assertEqual([r["text"] for r in x["screening_candidates"]],["Child rule"]*10)
        self.assertLess(len(json.dumps(x)),len(json.dumps(rows)))

    def test_audit_accounts_for_all_uploaded_evidence(self):
        evidence=[Evidence(f"D1U{i}","Law",str(i),"National rule "+str(i),"a.pdf") for i in range(1,65)]
        audit={}
        def call(rules,data):
            return {"screened":[{"id":r["id"],"relevant":False,"quote":""}
                                for r in data["screening_candidates"]]}
        _,complete,_=progressive_candidates(evidence[:40],evidence,{},[],call,audit=audit)
        self.assertTrue(complete)
        seen=set(audit["initial_candidate_ids"])
        for batch in audit["screening_batches"]:
            seen.update(batch["examined_ids"])
        self.assertEqual(seen,{e.id for e in evidence})

if __name__=="__main__":unittest.main()
