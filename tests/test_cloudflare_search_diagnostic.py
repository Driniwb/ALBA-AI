import unittest
from unittest.mock import Mock
from cloudflare_search_diagnostic import run_cloudflare_search_test, TEST_QUERY

class CloudflareSearchDiagnosticTests(unittest.TestCase):
    def test_success(self):
        post = Mock()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"items": [
            {"url": "https://eur-lex.europa.eu/eli/dir/2019/520/oj",
             "title": "Directive 2019/520", "description": "Public legal text."}]}
        result = run_cloudflare_search_test("account", "token", post=post)
        self.assertTrue(result["ok"])
        self.assertIn("EUR-Lex result: yes", result["message"])
        self.assertEqual(post.call_args.kwargs["json"]["query"], TEST_QUERY)
        self.assertEqual(post.call_args.kwargs["json"]["provider"], "ceramic")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_forbidden(self):
        post = Mock()
        post.return_value.status_code = 403
        result = run_cloudflare_search_test("account", "token", post=post)
        self.assertFalse(result["ok"])
        self.assertIn("AI Gateway Read", result["message"])

    def test_missing_credentials(self):
        post = Mock()
        self.assertFalse(run_cloudflare_search_test("", "", post=post)["ok"])
        post.assert_not_called()
