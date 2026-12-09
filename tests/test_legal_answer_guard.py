import unittest
from legal_answer_guard import legal_evidence_gap
from legal_research_engine import ResearchBundle, ResearchSource
from web_search import WebSearch, WebSource, wants_web, SEARCH_MODES

Q = "Identifiko legjislacionin shqiptar që përafron Direktivën (BE) 2019/520. Krahasoje me Italinë."
URL = "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32019L0520"

class LegalAnswerGuardTests(unittest.TestCase):
    def test_no_verified_text(self):
        bundle = ResearchBundle()
        bundle.sources.append(ResearchSource("EUR-Lex", URL, "entry_point", "Link only"))
        bundle.evidence = "Official retrieval failed (HTTP 202)."
        self.assertIn("Nuk arrita", legal_evidence_gap(Q, [], bundle, None))

    def test_unrelated_web_result_does_not_pass(self):
        web = WebSearch(sources=[WebSource("Insurance", URL, "Unrelated insurance passage. " * 10)])
        self.assertIsNotNone(legal_evidence_gap(Q, [], ResearchBundle(), web))

    def test_official_search_excerpt(self):
        web = WebSearch(sources=[WebSource("Directive (EU) 2019/520", URL,
            "Directive (EU) 2019/520 concerns interoperability of electronic road toll systems and cross-border exchange of information.")])
        self.assertIsNone(legal_evidence_gap(Q, [], ResearchBundle(), web))

    def test_official_text(self):
        bundle = ResearchBundle()
        bundle.sources.append(ResearchSource("EUR-Lex", URL, "retrieved_text", "Read excerpt"))
        bundle.evidence = "Public text of the directive."
        self.assertIsNone(legal_evidence_gap(Q, [], bundle, None))

    def test_general_chat_unaffected(self):
        self.assertIsNone(legal_evidence_gap("Explain legal hierarchy.", [], ResearchBundle(), None))

    def test_auto_legal_search(self):
        self.assertEqual(SEARCH_MODES[0], "Auto")
        self.assertTrue(wants_web("Auto", Q))
