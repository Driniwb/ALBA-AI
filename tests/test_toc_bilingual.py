"""Offline phase 4 regressions; model outputs are mocked."""
import unittest
from unittest.mock import Mock
from io import BytesIO
import json
from docx import Document
from toc_builder import Provision
from toc_analysis import Evidence,Finding,export_analysis
from toc_template import built_in_blank_toc,create_toc_using_template
from toc_bilingual import translate_reviewed,translate_selected,translate_labels,extra_issues
from toc_quality import TocQualityError
from toc_glossary import glossary_prompt

class BilingualTests(unittest.TestCase):
    def response(self,value):
        r=Mock(status_code=200)
        r.json.return_value={"result":{"response":value}}
        return r

    def test_reviewed_translation_retains_source(self):
        unit=Provision("1.1","1. The competent authority shall perform the checks.")
        translated="1. Autoriteti kompetent kryen kontrollet."
        post=Mock(side_effect=[self.response(translated),self.response('{"accepted":true,"issues":[]}')])
        result,_=translate_reviewed(unit,"account","token",post=post)
        self.assertEqual(result,translated)
        self.assertEqual(unit.text,"1. The competent authority shall perform the checks.")
        self.assertEqual(post.call_count,2)
        self.assertIn("Autoriteti kompetent",post.call_args_list[0].kwargs["json"]["messages"][0]["content"])
        review=json.loads(post.call_args_list[1].kwargs["json"]["messages"][1]["content"])
        self.assertEqual(review["source"],unit.text)

    def test_rejected_review_is_retried_and_then_blocked(self):
        unit=Provision("1.1","1. The authority shall inspect all vehicles.")
        wrong="1. Autoriteti mund të kontrollojë të gjitha automjetet."
        reject='{"accepted":false,"issues":["Permission replaces duty."]}'
        post=Mock(side_effect=[self.response(wrong),self.response(reject),
                               self.response(wrong),self.response(reject)])
        with self.assertRaises(TocQualityError):
            translate_reviewed(unit,"account","token",post=post)
        self.assertEqual(post.call_count,4)

    def test_review_failure_exposes_reference_and_resumable_feedback(self):
        unit=Provision("Act title","General provisions")
        reject='{"accepted":false,"issues":["Correct the heading terminology."]}'
        post=Mock(side_effect=[self.response("Rregullat e përgjithshme"),self.response(reject),
                               self.response("Rregullat e përgjithshme"),self.response(reject)])
        with self.assertRaises(TocQualityError) as ctx:
            translate_reviewed(unit,"a","t",post=post)
        error=ctx.exception
        self.assertIn("Titulli i aktit",str(error))
        self.assertEqual(error.repair_feedback,"Correct the heading terminology.")
        self.assertIn("Rregullat e përgjithshme",error.resume_feedback)
        self.assertIn("Rregullat e përgjithshme",post.call_args_list[2].kwargs["json"]["messages"][1]["content"])
        resume=Mock(side_effect=[self.response("Dispozitat e përgjithshme"),self.response('{"accepted":true,"issues":[]}')])
        text,_=translate_reviewed(unit,"a","t",post=resume,initial_feedback=error.resume_feedback)
        self.assertEqual(text,"Dispozitat e përgjithshme")
        self.assertIn("Correct the heading terminology.",resume.call_args_list[0].kwargs["json"]["messages"][1]["content"])

    def test_nested_legal_reference_visible_on_quality_error(self):
        error=TocQualityError(["Known structural error."],reference="ANNEX II / Article 3.1 [s2]")
        self.assertIn("ANNEX II / Article 3.1 [s2]",str(error))
        self.assertNotIn("arbitrary source sentence",str(TocQualityError(["Error"],reference="arbitrary source sentence")))

    def test_list_order_technical_symbols_and_acronyms(self):
        self.assertTrue(extra_issues("a) ADR\nb) RID","b) ADR\na) RID"))
        self.assertTrue(extra_issues("ADR\tRID","ADR RID"))
        self.assertTrue(extra_issues("ICAO standards","International standards"))
        self.assertFalse(extra_issues("a) ADR\t10 kPa","a) ADR\t10 kPa"))

    def test_only_selected_evidence_is_translated_once(self):
        key=("Ligj A","a.pdf")
        items=[Evidence("D1U1",key[0],"4.1","Autoriteti kryen kontrolle.",key[1]),
               Evidence("D1U2",key[0],"4.2","Autoriteti merr masa.",key[1])]
        cache={}
        translator=Mock(return_value=("The authority performs checks.",[]))
        for _ in range(2):
            translate_selected(items,["D1U1"],cache,{key:"sq"},target="en",
                               account="a",token="t",translator=translator)
        translator.assert_called_once()
        self.assertEqual(set(cache),{"D1U1"})
        self.assertEqual(items[0].text,"Autoriteti kryen kontrolle.")

    def test_same_language_preserves_original(self):
        key=("Ligj A","a.pdf")
        e=Evidence("D1U1",key[0],"4.1","Autoriteti kryen kontrolle.",key[1])
        translator=Mock(side_effect=AssertionError("Unexpected API call"))
        cache=translate_selected([e],[e.id],{},{key:"sq"},target="sq",
                                 account="a",token="t",translator=translator)
        self.assertEqual(cache[e.id],e.text)
        translator.assert_not_called()

    def test_act_label_is_translated_once(self):
        key=("Udhëzim nr. 6","a.pdf")
        label="Udhëzim nr. 6, datë 03.06.2010"
        translator=Mock(return_value=("Instruction No 6, dated 03.06.2010",[]))
        cache={}
        for _ in range(2):
            translate_labels({key:label},cache,{key:"sq"},target="en",
                             account="a",token="t",translator=translator)
        translator.assert_called_once()
        self.assertEqual(cache[key],"Instruction No 6, dated 03.06.2010")

    def test_bilingual_export_preserves_codes_status_and_original_register(self):
        unit=Provision("1.1","1. The authority shall inspect.")
        e=Evidence("D1U1","Udhëzim nr. 6, datë 03.06.2010","4.1","1. Autoriteti kryen kontrolle.","a.pdf")
        key=(e.act,e.source)
        blank=create_toc_using_template(built_in_blank_toc(language="en"),[unit],"Regulation test",output_language="en")
        kwargs=dict(scope="Legjislacioni në fuqi",language="en",
                    display_labels={key:"Instruction No 6, dated 03.06.2010"},source_languages={key:"sq"})
        f={"1.1":Finding((e.id,),"F","—")}
        with self.assertRaises(ValueError):
            export_analysis(blank,[unit],f,[e],display_texts={},**kwargs)
        result=export_analysis(blank,[unit],f,[e],
                               display_texts={e.id:"1. The authority performs checks."},**kwargs)
        doc=Document(BytesIO(result))
        row=doc.tables[0].rows[3]
        self.assertEqual([row.cells[i].text for i in (0,2,3,4,5,6)],
                         ["1.1","1.1","4.1","1. The authority performs checks.","F","—"])
        self.assertIn("Instruction No 6",doc.tables[0].rows[0].cells[2].text)
        self.assertIn(e.act,"\n".join(p.text for p in doc.paragraphs))
        self.assertEqual(e.text,"1. Autoriteti kryen kontrolle.")

    def test_contextual_glossary(self):
        p=glossary_prompt("Without prejudice to the competent authority","sq")
        self.assertIn("Pa cenuar",p)
        self.assertIn("Autoriteti kompetent",p)
        self.assertNotIn("Seasonal workers",p)

if __name__=="__main__":
    unittest.main()
