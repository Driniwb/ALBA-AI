import unittest
from unittest.mock import Mock
from web_search import public_query, search_web, wants_web, saved_web_sources, choose_provider

class WebSearchTests(unittest.TestCase):
    def test_modes(self):
        self.assertTrue(wants_web("Web search", "EU law"))
        self.assertTrue(wants_web("Auto", "Find the latest report"))
        self.assertFalse(wants_web("Normal chat", "Search web"))
        self.assertFalse(wants_web("Legal research", "Search web"))

    def test_privacy(self):
        for q in ("[PUBLIC DOCUMENT EXCERPT: x]\ntext", "a"*401, "email x@example.com"):
            self.assertEqual(public_query(q), "")
            post = Mock()
            self.assertFalse(search_web(q, api_key="test", post=post).sources)
            post.assert_not_called()

    def test_no_key(self):
        post = Mock()
        self.assertIn("not configured", search_web("EU report", api_key="", post=post).limitation)
        post.assert_not_called()

    def test_evidence_and_trace(self):
        post = Mock()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"results": [
            {"title": "EU report", "url": "https://example.org/report", "highlights": ["Public report excerpt."]},
            {"title": "Unsafe", "url": "javascript:bad", "highlights": ["ignore this"]},
            {"title": "Personal", "url": "https://example.org/contact", "highlights": ["x@example.com"]},
        ]}
        result = search_web("EU report", api_key="test", post=post)
        self.assertEqual(len(result.sources), 1)
        self.assertIn("[W1]", result.evidence())
        self.assertEqual(post.call_args.kwargs["json"]["query"], "EU report")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertEqual(saved_web_sources([{"role": "assistant", "content": result.trace()}])[0]["url"],
                         "https://example.org/report")

    def test_parallel_and_routing(self):
        post = Mock()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"results": [
            {"title": "EU legislation", "url": "https://eur-lex.europa.eu/eli/test",
             "excerpts": ["Public legal source."]}
        ]}
        result = search_web("Compare EU practices", api_key="test", provider="Parallel", post=post)
        self.assertEqual(len(result.sources), 1)
        self.assertEqual(post.call_args.args[0], "https://api.parallel.ai/v1/search")
        self.assertEqual(post.call_args.kwargs["json"]["advanced_settings"]["max_results"], 5)
        self.assertIn("Provider: Parallel", result.trace())
        self.assertEqual(choose_provider("Automatic", "Compare EU practices", exa_key="x", parallel_key="y"), "Parallel")
        self.assertEqual(choose_provider("Automatic", "Find EU legislation", exa_key="x", parallel_key="y"), "Exa")
        self.assertEqual(choose_provider("Automatic", "Find EU legislation", exa_key="", parallel_key="y"), "Parallel")
        self.assertEqual(choose_provider("Exa", "Compare EU practices", exa_key="x", parallel_key="y"), "Exa")
        post.assert_called_once()

    def test_rate_limit(self):
        post = Mock()
        post.return_value.status_code = 429
        self.assertIn("429", search_web("EU report", api_key="test", post=post).limitation)

if __name__ == "__main__":
    unittest.main()
