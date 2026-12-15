"""Regression cases for the consolidated Albanian law numbering seen in Law 79/2021."""
import unittest
from toc_parser import split_document_units
from toc_units import split_toc_units
from toc_builder import restore_pdf_split_headings
from toc_context import path

class ConsolidatedLawTests(unittest.TestCase):
    def test_inserted_articles_and_points_and_transitional(self):
        source=("LIGJ\nNr. 79/2021\nVENDOSI:\nNeni 19\nLlojet e vizave\n"
                "3. Autoriteti përjashton këto kategori:\na) Kategoria e parë;\nç) Kategoria e fundit.\n"
                "3/1. Periudha e vlefshmërisë zgjatet.\n"
                "3/2. Autoriteti vendos në rastet kur:\na) Cenohet siguria publike;\nb) Ka shkaqe të tjera.\n"
                "4. Zbatohet vendimi.\nNeni 33\nTitulli\n1. Autoriteti vendos.\n"
                "Neni 33/1\nTitulli i shtuar\n1. Autoriteti merr masa.\n"
                "Neni 46/1\n1. I huaji aplikon.\nNeni 85/1\n1. I huaji pajiset me leje.\n"
                "Neni 147\nShfuqizime\n1. Ligji i mëparshëm shfuqizohet.\n2. Aktet zbatohen.\n"
                "Dispozitë kalimtare\n(Parashikuar me ligjin nr. 43/2025)\n"
                "1. Leja mbetet e vlefshme.\n2. Dokumenti zëvendësohet.\n"
                "Neni 148\nHyrja në fuqi\nKy ligj hyn në fuqi pas botimit.")
        units=split_document_units(source,national=True)
        refs=[u.reference for u in units]
        self.assertEqual(len(refs),len(set(refs)))
        for ref in ("19.3.a","19.3/1","19.3/2","19.3/2.a","33.1","33/1.1","46/1.1","85/1.1","147.1","147.2","Dispozitë kalimtare.1","Dispozitë kalimtare.2","Neni 148"):
            self.assertIn(ref,refs)
        self.assertEqual("\n".join(u.text for u in units),source)
        self.assertEqual(path("19.3/2.a"),("19","3/2","a"))
        self.assertNotEqual(path("33/1.1")[0],path("33.1")[0])

    def test_large_national_corpus_does_not_hit_eu_limit(self):
        source="\n".join("Neni "+str(i)+"\n"+"\n".join(str(j)+". Autoriteti kryen kontrolle." for j in range(1,7)) for i in range(1,152))
        self.assertEqual(len(split_document_units(source,national=True)),906)
        with self.assertRaisesRegex(ValueError,"750"):
            split_toc_units(source)

    def test_split_inserted_article_heading(self):
        self.assertEqual(restore_pdf_split_headings("Neni\n33/1\nTitulli"),("Neni 33/1\nTitulli",True))

if __name__=="__main__":unittest.main()
