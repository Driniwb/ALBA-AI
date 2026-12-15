"""Resume without re-running classified rows; never trust unknown evidence IDs."""
import json
import unittest
from io import BytesIO
from unittest.mock import patch
from docx import Document
from toc_analysis import Evidence,Finding,export_analysis
from toc_builder import Provision
from toc_template import built_in_blank_toc,create_toc_using_template
from toc_existing import import_existing_toc,require_preserved_cells
from toc_resume import project_identity,pack_project,restore_project,resume_word

class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.units=[Provision("1.1","Shtetet anëtare sigurojnë që autoriteti kompetent të kryejë kontrollet."),
                    Provision("1.2","Shtetet anëtare sigurojnë që autoriteti të raportojë çdo vit."),
                    Provision("1.3","Shtetet anëtare miratojnë dispozitat e nevojshme.")]
        self.e=Evidence("D1U1","Ligj nr. 79/2021","4.1",
                        "Autoriteti kompetent kryen kontrolle dhe harton raporte në përputhje me kërkesat e ligjit.","law.pdf | SHA256 abc")
        self.evidence=[self.e]
        self.scope="Legjislacioni në fuqi"
        self.key=(self.e.act,self.e.source)
        self.findings={"1.1":Finding((self.e.id,),"F","—"),
                       "1.2":Finding((),"","")}
        self.identity=project_identity(self.units,self.evidence,self.scope,"sq",False)
        self.blank=create_toc_using_template(built_in_blank_toc(language="sq"),self.units,
                                            "Direktiva 2014/36/BE",output_language="sq")
    def backup(self):
        return pack_project(self.identity,self.findings,self.evidence,
            {self.e.id:self.e.text},{self.key:self.e.act},{self.key:"sq"},"sq")
    def word(self):
        return export_analysis(self.blank,self.units,self.findings,self.evidence,
            scope=self.scope,language="sq",preliminary_draft=True)
    def test_checkpoint_restores_only_classified_rows(self):
        raw=self.backup()
        with patch("requests.post",side_effect=AssertionError("Unexpected API call")):
            restored,display,titles=restore_project(raw,self.identity,self.units,self.evidence,"sq")
        self.assertEqual(restored,{"1.1":self.findings["1.1"]})
        self.assertEqual(display,{self.e.id:self.e.text})
        self.assertEqual(titles,{self.key:self.e.act})
        self.assertEqual([u.reference for u in self.units if u.reference not in restored],["1.2","1.3"])
        self.assertNotIn(self.e.text,raw)
    def test_checkpoint_rejects_modified_input_and_ids(self):
        changed=[Evidence(self.e.id,self.e.act,self.e.reference,self.e.text,"law.pdf | SHA256 different")]
        identity=project_identity(self.units,changed,self.scope,"sq",False)
        self.assertNotEqual(identity,self.identity)
        with self.assertRaises(ValueError):
            restore_project(self.backup(),identity,self.units,changed,"sq")
        value=json.loads(self.backup());value["rows"]["1.1"]["ids"]=["INVENTED"]
        with self.assertRaises(ValueError):
            restore_project(json.dumps(value),self.identity,self.units,self.evidence,"sq")
    def test_word_resume_and_export(self):
        word=self.word()
        prepared=import_existing_toc("draft.docx",word,"sq",allow_replace=True)
        with patch("requests.post",side_effect=AssertionError("Unexpected API call")):
            restored,display,skipped=resume_word(word,prepared.units,self.evidence,self.scope,"sq")
        self.assertEqual(restored,{"1.1":self.findings["1.1"]})
        self.assertEqual(display,{self.e.id:self.e.text})
        self.assertEqual(skipped,0)
        restored["1.2"]=Finding((self.e.id,),"P","Nuk përcaktohet raportimi vjetor.")
        result=export_analysis(word,prepared.units,restored,self.evidence,scope=self.scope,language="sq",
                               preserve_existing=True,preliminary_draft=True)
        require_preserved_cells(word,result)
        table=Document(BytesIO(result)).tables[0]
        self.assertEqual(table.rows[3].cells[5].text,"F")
        self.assertEqual(table.rows[4].cells[5].text,"P")
    def test_word_rejects_changed_national_text_and_catalogue(self):
        doc=Document(BytesIO(self.word()))
        doc.tables[0].rows[3].cells[4].text="Tekst i ndryshuar."
        stream=BytesIO();doc.save(stream)
        restored,display,skipped=resume_word(stream.getvalue(),self.units,self.evidence,self.scope,"sq")
        self.assertFalse(restored);self.assertFalse(display);self.assertEqual(skipped,1)
        changed=[Evidence(self.e.id,"Ligj nr. 80/2021",self.e.reference,self.e.text,self.e.source)]
        self.assertEqual(resume_word(self.word(),self.units,changed,self.scope,"sq"),({},{},1))
    def test_word_resume_na_without_evidence(self):
        findings={"1.1":Finding((),"N/A","Dispozitë institucionale e BE-së.")}
        word=export_analysis(self.blank,self.units,findings,self.evidence,scope=self.scope,language="sq")
        restored,_,skipped=resume_word(word,self.units,self.evidence,self.scope,"sq")
        self.assertEqual(restored,findings);self.assertEqual(skipped,0)

if __name__=="__main__": unittest.main()
