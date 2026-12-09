import unittest
from legal_answer_guard import legal_evidence_gap, research_evidence_gap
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


class ReliabilityPolicyTests(unittest.TestCase):
    def test_failed_current_research(self):
        for question in (
            "Gjej statistikat aktuale të aksidenteve.",
            "Identify the latest public report.",
            "Identifiko legjislacionin shqiptar për tarifimin.",
            "Find case law on road charges.",
        ):
            self.assertIsNotNone(research_evidence_gap(question, [], ResearchBundle(), None))

    def test_failed_web_request(self):
        self.assertIsNotNone(research_evidence_gap("Find this report", [], ResearchBundle(),
            WebSearch(limitation="HTTP 429"), web_requested=True))

    def test_general_concept_and_drafting(self):
        for question in ("Explain legal hierarchy.", "Draft a model authorisation clause.",
                         "Shpjego dallimin mes autorizimit dhe licencimit."):
            self.assertIsNone(research_evidence_gap(question, [], ResearchBundle(), None))

    def test_document_must_identify_named_act(self):
        question = Q + "\n\n[PUBLIC DOCUMENT EXCERPT: report.pdf]\n" + "Unrelated content. " * 10
        self.assertIsNotNone(legal_evidence_gap(question, [], ResearchBundle(), None))

    def test_document_with_named_act(self):
        question = Q + "\n\n[PUBLIC DOCUMENT EXCERPT: directive.pdf]\n" + (
            "Directive (EU) 2019/520 on interoperability of electronic road toll systems. " * 2)
        self.assertIsNone(legal_evidence_gap(question, [], ResearchBundle(), None))
