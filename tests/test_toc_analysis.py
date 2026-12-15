"""Offline tests for evidence-bound concordance; no live model calls."""
from io import BytesIO
import unittest
from docx import Document
from toc_builder import Provision
from toc_template import built_in_blank_toc, create_toc_using_template
from toc_analysis import Evidence, Finding, validate_finding, export_analysis, candidates_for, analyse_unit

class TocAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.units=[Provision("1.1","Article 1\n1. Member States shall act."),
                    Provision("2.1","Article 2\n1. Member States shall report.")]
        self.evidence=[
            Evidence("D1U1","Law A","1.1","Neni 1\n1. Autoriteti vepron.","a.docx"),
            Evidence("D2U1","Law B","3.1","Neni 3\n1. Autoriteti raporton.","b.docx")]

    def test_model_cannot_supply_nonexistent_reference_or_text(self):
        with self.assertRaises(ValueError):
            validate_finding({"ids":["D99U1"],"status":"F","comment":"—"},self.evidence,allow_negative=True)
        with self.assertRaises(ValueError):
            validate_finding({"ids":[],"status":"F","comment":"—"},self.evidence,allow_negative=True)
        with self.assertRaises(ValueError):
            validate_finding({"ids":["D1U1"],"status":"F","comment":"—","text":"invented"},self.evidence,allow_negative=True)

    def test_no_negative_classification_without_complete_evidence(self):
        f=validate_finding({"ids":[],"status":"N","comment":"Reporting requirement absent."},self.evidence,allow_negative=False)
        self.assertEqual(f.status,"")
        with self.assertRaises(ValueError):
            validate_finding({"ids":[],"status":"N/A","comment":"—"},self.evidence,allow_negative=True)

    def test_complete_word_keeps_original_eu_and_national_text(self):
        blank=create_toc_using_template(built_in_blank_toc(),self.units,"Directive test")
        result=export_analysis(blank,self.units,{"1.1":Finding(("D1U1","D2U1"),"F","—")},
            self.evidence,scope="Legjislacioni në fuqi",language="sq")
        table=Document(BytesIO(result)).tables[0]
        self.assertEqual(len(table.columns),7)
        self.assertEqual(table.rows[3].cells[1].text,self.units[0].text)
        self.assertEqual(table.rows[3].cells[2].text,"1.1\n\n1.2")
        self.assertEqual(table.rows[3].cells[3].text,"1.1\n\n3.1")
        self.assertEqual(table.rows[3].cells[4].text,"\n\n".join(e.text for e in self.evidence))
        self.assertEqual(table.rows[3].cells[5].text,"F")
        self.assertEqual(table.rows[4].cells[5].text,"")
        self.assertEqual(table.rows[4].cells[6].text,"")

    def test_uploaded_docs_only_end_to_end(self):
        from toc_analysis import national_evidence
        from toc_workflow import prepare_toc, export_word
        from unittest.mock import patch
        import json

        def docx(text):
            doc=Document()
            for line in text.split("\n"):
                doc.add_paragraph(line)
            out=BytesIO()
            doc.save(out)
            return out.getvalue()

        eu=prepare_toc("synthetic-eu.docx",docx(
            "DIREKTIVA (BE) 2025/999\n"
            "Neni 1\nDetyrimet\n"
            "1. Autoriteti kompetent kontrollon respektimin e kërkesave dhe publikon raportin.\n"
            "Neni 2\nSanksionet\n"
            "1. Shtetet Anëtare parashikojnë sanksione efektive dhe proporcionale."
        ))
        evidence=national_evidence("a.docx",docx(
            "LIGJ TEST A\nNeni 4\nKontrolli\n"
            "1. Autoriteti kompetent kontrollon respektimin e kërkesave."
        ),"Ligj test A (synthetic)",1)
        evidence+=national_evidence("b.docx",docx(
            "LIGJ TEST B\nNeni 7\nRaportimi\n"
            "1. Autoriteti kompetent publikon raportin."
        ),"Ligj test B (synthetic)",2)

        class Response:
            status_code=200
            def __init__(self, result): self.result=result
            def json(self): return {"result":{"response":json.dumps(self.result)}}

        def post(url, **kwargs):
            self.assertIn("api.cloudflare.com/",url)
            context=json.loads(kwargs["json"]["messages"][1]["content"].split("\nDRAFT TO CHALLENGE:")[0])
            self.assertEqual({e["id"] for e in context["candidates"]},{"D1U1","D2U1"})
            if context["eu_reference"]=="1.1":
                return Response({"ids":["D1U1","D2U1"],"status":"F","comment":"—"})
            return Response({"ids":[],"status":"N","comment":"Mungojnë sanksionet."})

        # No network calls or external source replacement. The AI is mocked.
        with patch("requests.get",side_effect=AssertionError("Unexpected external source lookup")):
            findings={u.reference:analyse_unit(u,"",evidence,account="test",token="test",
                scope="Legjislacioni në fuqi",corpus_confirmed=False,post=post)
                for u in eu.units}
            result=export_analysis(export_word(eu,output_language="sq"),
                eu.units,findings,evidence,scope="Legjislacioni në fuqi",language="sq")
        table=Document(BytesIO(result)).tables[0]
        self.assertEqual(len(table.rows),5)
        self.assertEqual(table.rows[3].cells[5].text,"F")
        self.assertEqual(table.rows[3].cells[4].text,"\n\n".join(e.text for e in evidence))
        self.assertEqual(table.rows[4].cells[5].text,"")
        self.assertEqual(table.rows[4].cells[6].text,"")
        self.assertIn("Vlerësim i pjesshëm",table.rows[0].cells[2].text)

    def test_public_national_pdf_cover_image_and_shtojca(self):
        from reportlab.pdfgen import canvas
        from reportlab.lib.utils import ImageReader
        from PIL import Image
        from toc_analysis import national_evidence
        out=BytesIO()
        pdf=canvas.Canvas(out)
        img=Image.new("RGB",(45,60),"black")
        pdf.drawImage(ImageReader(img),280,700,width=30,height=40)
        pdf.drawString(50,620,"UDHEZIM Nr. 6, date 03.06.2010")
        pdf.showPage()
        for y,line in enumerate([
            "Neni 1","Qellimi","1. Autoriteti kompetent kontrollon zbatimin.",
            "Neni 2","Mbikeqyrja","1. Autoriteti raporton.",
            "SHTOJCA I","Kerkesat teknike","Kerkesa e pare.",
            "SHTOJCA II","Kushtet","1. Certifikata duhet te permbaje:",
            "(a) emrin e autoritetit;",
            "(b) daten e leshimit.",
        ]):
            pdf.drawString(50,780-y*22,line)
        pdf.save()
        items=national_evidence("test.pdf",out.getvalue(),"Udhezim test",1)
        refs=[e.reference for e in items]
        self.assertIn("1.1",refs)
        self.assertIn("SHTOJCA I",refs)
        self.assertIn("SHTOJCA II.1.a",refs)
        self.assertNotIn("UDHEZIM Nr.",items[0].text)

    def test_old_oj_joined_footer_is_removed_but_normative_reference_remains(self):
        from toc_builder import clean_eurlex_pdf_text
        body="Publication shall take the form of references in the Official Journal of the European Union."
        text=body+"\n31.3.2004 EN L 96/13Official Journal of the European Union\nL 96/14 EN 31.3.2004Official Journal of the European Union"
        cleaned,removed=clean_eurlex_pdf_text(text)
        self.assertEqual(cleaned,body)
        self.assertEqual(len(removed),2)

    def test_same_number_is_retrieval_signal_across_languages(self):
        from toc_analysis import candidates_for
        evidence=[Evidence(f"D1U{i}","Law",str(i),"Tekst kombetar","file") for i in range(1,70)]
        selected,_=candidates_for(Provision("Article 65","Air navigation services"),"",evidence)
        self.assertEqual(selected[0].reference,"65")

    def test_national_reference_from_cover_not_cited_law(self):
        from toc_analysis_ui import national_reference_from_text
        cover=("REPUBLIKA E SHQIPËRISË\nMINISTRI\n\nUDHËZIM\n\n"
               "Nr.6, datë 03.06.2010\n\nMbi\n"
               "Dispozitat e Shërbimit të Navigimit Ajror në\n"
               "Qiellin e Vetëm Evropian\n\n"
               "Në zbatim të nenit 102 të Kushtetutës\n"
               "LIGJ Nr. 9658, datë 18.12.2006\nNeni 1")
        label=national_reference_from_text(cover)
        self.assertIn("Nr.6, datë 03.06.2010",label)
        self.assertIn("Navigimit Ajror",label)
        self.assertNotIn("9658",label)
        self.assertEqual(national_reference_from_text(
            "Hyrje\nNë zbatim të ligjit\nLIGJ Nr. 9658, datë 18.12.2006\nNeni 1"),"")

    def test_spaced_act_heading_as_extracted_from_albanian_pdf(self):
        from toc_analysis_ui import national_reference_from_text
        source = (
            "REPUBLIKA E SHQIPËRISË\nMINISTRI\n"
            "U D H Ë Z I M\nNr.6, datë 03.06.2010\nMbi\n"
            "Dispozitat e Shërbimit të Navigimit Ajror në\n"
            "Qiellin e Vetëm Evropian\n"
            "(Rregullore për dispozitat e shërbimit)\n"
            "Në zbatim të nenit 102 të Kushtetutës"
        )
        label = national_reference_from_text(source)
        self.assertTrue(label.startswith("UDHËZIM Nr.6, datë 03.06.2010"))
        self.assertIn("Navigimit Ajror", label)

    def test_full_toc_button_visible_without_manual_reference_or_consent_checkbox(self):
        from streamlit.testing.v1 import AppTest
        script = """
from types import SimpleNamespace
from unittest.mock import patch
import toc_analysis_ui
class Upload:
    name = "udhezim.pdf"
    def getvalue(self): return b"synthetic"
with patch.object(toc_analysis_ui, "_local_reference",
                  side_effect=AssertionError("National parsing must wait for the Create ToC click")):
    toc_analysis_ui.render_analysis(
        SimpleNamespace(source_id="test-eu"), b"", {}, "en",
        scope="Legjislacioni në fuqi",files=[Upload()])
"""
        app=AppTest.from_string(script).run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.button(key="toc_start_analysis").label,"Create ToC")
        self.assertFalse(app.button(key="toc_start_analysis").disabled)
        self.assertEqual(len(app.text_input),0)

    def test_act_code_and_numeric_articles(self):
        full=("UDHËZIM Nr.6, datë 03.06.2010 Mbi shërbimet"
              " [Në fuqi (sipas objektit të zgjedhur)]")
        units=[Provision("Article 4","Article 4\nEU legal text"),self.units[1]]
        evidence=[Evidence("D1U1",full,"Neni 4","National text A","same.pdf"),
                  Evidence("D1U2",full,"4.2","National text B","same.pdf")]
        blank=create_toc_using_template(built_in_blank_toc(),units,"Regulation test")
        doc=Document(BytesIO(export_analysis(blank,units,
            {"Article 4":Finding(("D1U1","D1U2"),"F","---")},evidence,
            scope="Legjislacioni në fuqi",language="sq")))
        table=doc.tables[0]
        self.assertEqual(table.rows[3].cells[0].text,"4")
        self.assertEqual(table.rows[3].cells[2].text,"1.1")
        self.assertEqual(table.rows[3].cells[3].text,"4; 4.2")
        self.assertEqual(table.rows[3].cells[4].text,"National text A\n\nNational text B")
        self.assertEqual(table.rows[3].cells[6].text,"—")
        self.assertIn("1.1. UDHËZIM Nr.6, datë 03.06.2010 Mbi shërbimet",table.rows[0].cells[2].text)
        self.assertNotIn("[Në fuqi",table.rows[0].cells[2].text)
        self.assertEqual(table.rows[4].cells[6].text,"")

    def test_redundant_sibling_provisions_are_pruned_after_review(self):
        import json
        evidence=[Evidence(f"D1U{i}","Law",f"7.{i}",f"National provision {i}","file")
                  for i in range(1,4)]
        answers=iter([
            {"ids":["D1U1","D1U2","D1U3"],"status":"F","comment":"—"},
            {"ids":["D1U1","D1U2","D1U3"],"status":"F","comment":"—"},
            {"ids":["D1U1"],"status":"F","comment":"—"}])
        class Response:
            status_code=200
            def json(self): return {"result":{"response":json.dumps(next(answers))}}
        finding=analyse_unit(Provision("7.1","Certification obligation"),"",evidence,
            account="test",token="test",scope="Legjislacioni në fuqi",
            corpus_confirmed=True,post=lambda *a,**kw:Response())
        self.assertEqual(finding.ids,("D1U1",))
        self.assertEqual(finding.status,"F")

    def test_dash_list_and_pdf_word_split(self):
        from toc_units import split_toc_units
        from toc_builder import reflow_pdf_article_text
        source="Article 6\nRequirements\nThe requirements include:\n— first;\n— second."
        units=split_toc_units(source)
        self.assertEqual([u.reference for u in units],["6.[1]","6.[2]"])
        self.assertEqual("\n".join(u.text for u in units),source)
        self.assertEqual(reflow_pdf_article_text("Monitor com-\npliance and third-\ncountry operators."),"Monitor compliance and third-country operators.")

    def test_act_codes_are_stable_and_grouped_in_catalogue_order(self):
        evidence=[
            Evidence("D1U1","Law A","Neni 16","A16","a.pdf"),
            Evidence("D1U2","Law A","17.5","A17.5","a.pdf"),
            Evidence("D2U1","Draft B [Projektakt]","14.10","B14.10","b.pdf"),
            Evidence("D3U1","Law C","30.1.b","C30.1.b","c.pdf")]
        blank=create_toc_using_template(built_in_blank_toc(),self.units,"Directive test")
        result=export_analysis(blank,self.units,
            {"1.1":Finding(("D3U1","D1U2","D2U1","D1U1"),"F","—"),
             "2.1":Finding(("D2U1",),"F","—")},
            evidence,scope="Projektakt",language="sq")
        t=Document(BytesIO(result)).tables[0]
        self.assertEqual(t.rows[3].cells[2].text,"1.1\n\n1.2\n\n1.3")
        self.assertEqual(t.rows[3].cells[3].text,"16; 17.5\n\n14.10\n\n30.1.b")
        self.assertEqual(t.rows[3].cells[4].text,"A16\n\nA17.5\n\nB14.10\n\nC30.1.b")
        self.assertEqual(t.rows[4].cells[2].text,"1.2")
        self.assertIn("1.2. Draft B (projektakt)",t.rows[0].cells[2].text)

    def test_albanian_letter_numbering_matches_national_source(self):
        from toc_units import split_toc_units
        text=("Neni 3\nFusha e zbatimit\n3. Ky ligj nuk zbatohet:\n"
              "a) rasti i parë;\nb) rasti i dytë;\nc) rasti i tretë;\n"
              "ç) rasti i katërt;\nd) rasti i pestë;\ndh) rasti i gjashtë.")
        items=split_toc_units(text)
        self.assertEqual([u.reference for u in items],
            ["3.3","3.3.a","3.3.b","3.3.c","3.3.ç","3.3.d","3.3.dh"])
        self.assertEqual("\n".join(u.text for u in items),text)

    def test_candidate_limit_is_not_complete_corpus(self):
        large=[Evidence(f"D1U{i}","Law","1",f"Provision {i}","file") for i in range(50)]
        selected,complete=candidates_for(self.units[0],"",large)
        self.assertFalse(complete)
        self.assertLess(len(selected),len(large))

    def test_disagreeing_review_is_unresolved(self):
        class Response:
            status_code=200
            def __init__(self, result): self.result=result
            def json(self): return {"result":{"response":self.result}}
        import json
        answers=iter([
            {"ids":["D1U1"],"status":"F","comment":"—"},
            {"ids":["D1U1"],"status":"P","comment":"Reporting is not covered."}])
        def post(*args,**kwargs):
            return Response(json.dumps(next(answers)))
        finding=analyse_unit(self.units[0],"",self.evidence,account="test",token="test",
            scope="Legjislacioni në fuqi",corpus_confirmed=True,post=post)
        self.assertEqual(finding.status,"")

if __name__=="__main__":
    unittest.main()
