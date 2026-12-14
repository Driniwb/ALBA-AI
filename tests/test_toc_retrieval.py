"""Tests for source-bound hybrid legal retrieval (no live API calls)."""
import unittest
from unittest.mock import Mock,patch
from toc_analysis import Evidence,candidates_for
from toc_builder import Provision
from toc_retrieval import LegalIndex,MODEL,MAX_CANDIDATES,_vectors

def item(i,text,ref=None,act="Law A",source="a.pdf"):
    return Evidence("D1U"+str(i),act,ref or str(i),text,source)

class LegalRetrievalTests(unittest.TestCase):
    def test_cross_language_local_concepts_outrank_number_only(self):
        items=[item(1,"Dispozita kalimtare"),item(9,"Autoriteti kompetent kryen inspektime periodike.")]
        selected,complete=LegalIndex(items).select(Provision("1","The competent authority shall carry out periodic inspections."))
        self.assertEqual(selected[0],items[1])
        self.assertTrue(complete)

    def test_semantic_vectors_reorder_candidates_and_are_reused(self):
        items=[item(i,"Other national legal provision") for i in range(1,51)]
        items[-1]=item(50,"Zbatimi i kësaj mase i takon organit përkatës.")
        unit=Provision("1","The competent authority shall implement the measure.")
        texts=[]
        def post(url,**kwargs):
            self.assertTrue(url.endswith(MODEL))
            batch=kwargs["json"]["text"]
            texts.extend(batch)
            self.assertLessEqual(len(batch),16)
            response=Mock(status_code=200)
            response.json.return_value={"success":True,"result":{"data":[
                [1.,0.] if t in (items[-1].text,unit.text) else [0.,1.] for t in batch]}}
            return response
        with patch("toc_retrieval.scan_text_fields",return_value=Mock(blocked=False)):
            index=LegalIndex(items).build_semantic([unit],account="a",token="t",post=post)
        self.assertEqual(index.mode,"semantic")
        self.assertEqual(len(texts),51)
        for _ in range(2):
            selected,complete=candidates_for(unit,"",items,index)
            self.assertEqual(selected[0],items[-1])
            self.assertIn(items[0],selected)
            self.assertEqual(len(selected),MAX_CANDIDATES)
            self.assertFalse(complete)
        self.assertEqual(len(texts),51)

    def test_small_corpus_is_not_transmitted_for_embedding(self):
        post=Mock(side_effect=AssertionError("Unnecessary embedding call"))
        items=[item(1,"Tekst juridik"),item(2,"Dispozitë tjetër")]
        index=LegalIndex(items).build_semantic([Provision("1","Source")],account="a",token="t",post=post)
        self.assertEqual(index.mode,"all")
        post.assert_not_called()
        self.assertTrue(index.select(Provision("1","Source"))[1])

    def test_service_failure_keeps_local_retrieval(self):
        items=[item(i,"Tekst juridik") for i in range(1,51)]
        post=Mock(side_effect=RuntimeError("Service unavailable"))
        with patch("toc_retrieval.scan_text_fields",return_value=Mock(blocked=False)):
            index=LegalIndex(items).build_semantic([Provision("45","Source")],account="a",token="t",post=post)
        self.assertEqual(index.mode,"fallback")
        selected,complete=index.select(Provision("45","Source"))
        self.assertEqual(selected[0].reference,"45")
        self.assertFalse(complete)

    def test_blocked_material_is_not_sent_in_embedding_batch(self):
        items=[item(i,"Tekst juridik") for i in range(1,51)]
        post=Mock()
        with patch("toc_retrieval.scan_text_fields",return_value=Mock(blocked=True)):
            index=LegalIndex(items).build_semantic([Provision("1","Source")],account="a",token="t",post=post)
        post.assert_not_called()
        self.assertEqual(index.mode,"fallback")

    def test_explicit_cross_reference_is_retrieved_within_same_act(self):
        items=[item(1,"Autoriteti kompetent kryen inspektime sipas nenit 99.")]
        items += [item(i,"Other legal provision") for i in range(2,55)]
        linked=item(99,"Kushtet e veçanta.")
        items.append(linked)
        unrelated=item(100,"Kushtet e veçanta.",ref="99",act="Law B",source="b.pdf")
        items.append(unrelated)
        selected,complete=LegalIndex(items).select(Provision("1","Competent authority inspections"))
        self.assertIn(linked,selected)
        self.assertNotIn(unrelated,selected)
        self.assertFalse(complete)

    def test_index_cannot_be_reused_for_different_documents(self):
        with self.assertRaises(ValueError):
            candidates_for(Provision("1","Source"),"",[item(1,"Changed")],LegalIndex([item(1,"Original")]))

    def test_response_validation(self):
        vectors=_vectors({"data":[{"index":1,"embedding":[0,2]},{"index":0,"embedding":[2,0]}]},2)
        self.assertEqual(vectors,[(1.,0.),(0.,1.)])
        for payload in (
            {"data":[[0,0]]},
            {"data":[[float("nan"),1]]},
            {"data":[[1,0],[1]]},
            {"success":False,"data":[[1,0]]},
        ):
            with self.assertRaises(ValueError):
                _vectors(payload,2 if len(payload["data"])==2 else 1)

if __name__=="__main__":
    unittest.main()
