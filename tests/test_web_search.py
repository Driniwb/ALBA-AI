import unittest
from unittest.mock import Mock
from web_search import public_query, search_web, wants_web, saved_web_sources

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
            {"title": "EU report", "url": "https://example.org/report", "content": "Public report excerpt."},
            {"title": "Unsafe", "url": "javascript:bad", "content": "ignore this"},
            {"title": "Personal", "url": "https://example.org/contact", "content": "x@example.com"},
        ]}
        result = search_web("EU report", api_key="test", post=post)
        self.assertEqual(len(result.sources), 1)
        self.assertIn("[W1]", result.evidence())
        self.assertEqual(post.call_args.kwargs["json"]["query"], "EU report")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertEqual(saved_web_sources([{"role": "assistant", "content": result.trace()}])[0]["url"],
                         "https://example.org/report")

    def test_rate_limit(self):
        post = Mock()
        post.return_value.status_code = 429
        self.assertIn("429", search_web("EU report", api_key="test", post=post).limitation)

if __name__ == "__main__":
    unittest.main()
