"""Phase 5 offline integrity and benchmark regressions."""
import unittest
from io import BytesIO
from docx import Document
from toc_builder import Provision
from toc_analysis import Evidence,Finding,export_analysis
from toc_legal_rules import Requirement,Assessment
from toc_template import built_in_blank_toc,create_toc_using_template
from toc_validator import require_findings,require_word_integrity
from toc_benchmark import compare,status

class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.u=Provision("1.1","The authority shall inspect.")
        self.e=Evidence("D1U1","Law A","4.1","The authority inspects.","a.pdf")
        self.r=Requirement("R1","shall inspect","obligation","Inspection")
        self.a=Assessment(self.r,"covered",((self.e.id,"authority inspects"),),"pre_accession","","Covered")
    def test_verified_status(self):
        require_findings([self.u],{"1.1":Finding((self.e.id,),"F","—",(self.a,))},[self.e],language="en",strict=True)
    def test_missing_audit_and_fabricated_evidence_blocked(self):
        for finding in (Finding((self.e.id,),"F","—"),Finding(("D99U1",),"F","—")):
            with self.assertRaises(ValueError):
                require_findings([self.u],{"1.1":finding},[self.e],language="en",strict=True)
    def test_invalid_anchor_or_quote_blocked(self):
        for a in (Assessment(Requirement("R1","fabricated","obligation","Inspection"),"covered",((self.e.id,"authority inspects"),),"pre_accession","","Covered"),
                  Assessment(self.r,"covered",((self.e.id,"fabricated"),),"pre_accession","","Covered")):
            with self.assertRaises(ValueError):
                require_findings([self.u],{"1.1":Finding((self.e.id,),"F","—",(a,))},[self.e],language="en",strict=True)
    def test_status_mismatch_blocked(self):
        with self.assertRaises(ValueError):
            require_findings([self.u],{"1.1":Finding((self.e.id,),"P","Gap",(self.a,))},[self.e],language="en",strict=True)
    def test_word_eu_text_integrity(self):
        blank=create_toc_using_template(built_in_blank_toc(language="en"),[self.u],"Directive test",output_language="en")
        f={"1.1":Finding((self.e.id,),"F","—",(self.a,))}
        word=export_analysis(blank,[self.u],f,[self.e],scope="Legjislacioni në fuqi",language="en",strict_validation=True)
        doc=Document(BytesIO(word))
        expected=[[doc.tables[0].rows[3].cells[j].text for j in range(2,7)]]
        doc.tables[0].rows[3].cells[1].text="Changed source"
        bad=BytesIO();doc.save(bad)
        with self.assertRaises(AssertionError):
            require_word_integrity(bad.getvalue(),blank,[self.u],expected,lambda x:x)

class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.ref={"sha256":"ref","rows":[{"row":1,"status":"F"},{"row":2,"status":"P"},{"row":3,"status":"N/A"}]}
        self.gen={"sha256":"gen","rows":[{"row":1,"status":"F"},{"row":2,"status":""},{"row":3,"status":"N"}]}
        self.cross={"reference_sha256":"ref","generated_sha256":"gen",
                    "same_legal_scope_and_versions_confirmed":True,"row_pairs_reviewed":True,
                    "pairs":[{"expert_row":1,"generated_row":1,"expert_evidence":["act:v1:4","act:v1:5"],"generated_evidence":["act:v1:4","act:v1:6"]},
                             {"expert_row":2,"generated_row":2}]}
    def test_unmatched_and_unclassified_counted(self):
        x=compare(self.ref,self.gen,self.cross)
        self.assertEqual(x["unmatched_expert_rows"],[3])
        self.assertEqual(x["classification_agreement_all_expert_rows_pct"],33.33)
        self.assertEqual(x["classification_agreement_matched_pct"],50.0)
        self.assertEqual(x["classification_coverage_pct"],33.33)
        self.assertEqual(x["evidence_precision_pct"],50.0)
        self.assertEqual(x["evidence_recall_pct"],50.0)
    def test_version_mismatch_blocked(self):
        with self.assertRaises(ValueError):
            compare(self.ref,self.gen,{**self.cross,"generated_sha256":"different"})
    def test_unreviewed_crosswalk_blocked(self):
        with self.assertRaises(ValueError):
            compare(self.ref,self.gen,{**self.cross,"row_pairs_reviewed":False})
    def test_duplicate_pairs_blocked(self):
        with self.assertRaises(ValueError):
            compare(self.ref,self.gen,{**self.cross,"pairs":self.cross["pairs"]+[self.cross["pairs"][0]]})
    def test_status_normalisation(self):
        self.assertEqual(status("Nuk aplikohet (N/A)"),"N/A")
        self.assertEqual(status("N/A"),"N/A")
        self.assertEqual(status("Unknown"),"")

if __name__=="__main__":unittest.main()
