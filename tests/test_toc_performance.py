"""Phase 6 offline regressions: no live AI or cross-session caching."""
import threading
import unittest
from unittest.mock import Mock,patch
from toc_performance import run_batch,validated_stage,request_key
from toc_progressive import PreparedCorpus,progressive_candidates
from toc_analysis import Evidence,analyse_unit_structured
from toc_builder import Provision

class PerformanceTests(unittest.TestCase):
    def test_two_rows_execute_concurrently_in_source_order(self):
        barrier=threading.Barrier(2,timeout=5)
        def worker(value):
            barrier.wait()
            return value*2
        results=run_batch([("1",3),("2",5)],worker)
        self.assertEqual([(r.key,r.value,r.error) for r in results],[("1",6,None),("2",10,None)])

    def test_success_is_retained_when_other_worker_fails(self):
        def worker(value):
            if value==2: raise RuntimeError("Temporary API error")
            return value
        results=run_batch([("1",1),("2",2)],worker)
        self.assertEqual(results[0].value,1)
        self.assertIsInstance(results[1].error,RuntimeError)

    def test_worker_budget_and_duplicate_keys(self):
        for jobs,workers in (([("1",1),("2",2),("3",3)],2),
                             ([("1",1),("1",2)],2),
                             ([("1",1)],3)):
            with self.assertRaises(ValueError):
                run_batch(jobs,lambda x:x,max_workers=workers)

    def test_stage_cache_requires_exact_input(self):
        cache={}
        call=Mock(return_value={"value":1})
        validate=lambda p:p["value"]
        for _ in range(2):
            self.assertEqual(validated_stage(cache,"rules",{"source":"A"},call,validate),1)
        self.assertEqual(call.call_count,1)
        validated_stage(cache,"rules",{"source":"B"},call,validate)
        validated_stage(cache,"other rules",{"source":"B"},call,validate)
        self.assertEqual(call.call_count,3)

    def test_invalid_stage_not_cached(self):
        cache={}
        with self.assertRaises(ValueError):
            validated_stage(cache,"rules",{"source":"A"},lambda *_:None,
                            Mock(side_effect=ValueError("Invalid")))
        self.assertEqual(cache,{})

    def test_prepared_corpus_rejects_modified_evidence(self):
        e=Evidence("D1U1","Law","1","The authority inspects.","a.pdf")
        corpus=PreparedCorpus([e])
        changed=Evidence("D1U1","Law","1","The authority may inspect.","a.pdf")
        with self.assertRaises(ValueError):
            progressive_candidates([changed],[changed],{},[],lambda *_:None,prepared=corpus)

    def test_resume_skips_successful_extraction_and_assessment(self):
        e=Evidence("D1U1","Law","1","The authority inspects.","a.pdf")
        u=Provision("1","The authority shall inspect.")
        requirements={"requirements":[{"anchor":"shall inspect","kind":"obligation","description":"Inspection"}]}
        assessment={"assessments":[{"id":"R1","outcome":"covered","evidence":[{"id":e.id,"quote":"authority inspects"}],"timing":"pre_accession","na_basis":"","reason":"Covered."}],"complete":True,"issue":""}
        cache={}
        corpus=PreparedCorpus([e])
        kwargs=dict(account="a",token="b",scope="Legjislacioni në fuqi",language="en",
                    corpus_confirmed=True,stage_cache=cache,prepared_corpus=corpus)
        with patch("toc_analysis._model",side_effect=[requirements,assessment,RuntimeError("temporary")]) as model:
            with self.assertRaises(RuntimeError):
                analyse_unit_structured(u,"",[e],**kwargs)
            self.assertEqual(model.call_count,3)
        self.assertEqual(len(cache),2)
        with patch("toc_analysis._model",return_value=assessment) as model:
            f=analyse_unit_structured(u,"",[e],**kwargs)
            self.assertEqual(f.status,"F")
            self.assertEqual(model.call_count,1)

    def test_progressive_screening_same_results_with_prepared_corpus(self):
        evidence=[Evidence(f"D1U{i}","Law",str(i),"National provision "+str(i),"a.pdf") for i in range(1,51)]
        def call(rules,data):
            return {"screened":[{"id":r["id"],"relevant":r["id"]=="D1U50",
                    "quote":r["text"] if r["id"]=="D1U50" else ""}
                    for r in data["screening_candidates"]]}
        args=(evidence[:40],evidence,{},[],call)
        self.assertEqual(progressive_candidates(*args),
                         progressive_candidates(*args,prepared=PreparedCorpus(evidence)))

if __name__=="__main__":unittest.main()
