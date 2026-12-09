import json
import unittest
from unittest.mock import Mock
from fact_verification import (
    Evidence, audit_answer, catalog_for_turn, answer_has_specific_claims,
    retrieved_excerpt_note,
)
from legal_research_engine import ResearchBundle, ResearchSource
from web_search import WebSearch, WebSource

QUESTION = "What is Directive (EU) 2019/520 about?"
URL = "https://eur-lex.europa.eu/eli/dir/2019/520/oj"
TEXT = "Directive (EU) 2019/520 concerns the interoperability of electronic road toll systems."
CATALOG = {"W1": Evidence("W1", TEXT, (URL,), "search excerpt")}
ANSWER = "Directive (EU) 2019/520 concerns electronic road toll interoperability. [W1]"

def review(rows, status=200):
    post = Mock()
    post.return_value.status_code = status
    post.return_value.json.return_value = {"success": True, "result": {
        "response": json.dumps({"rows": rows})}}
    return post

def row(id=1, verdict="supported", source="W1", quote=TEXT):
    return {"id": id, "verdict": verdict,
            "evidence": [{"source": source, "quote": quote}] if verdict == "supported" else []}

class FactVerificationTests(unittest.TestCase):
    def audit(self, answer, post, catalog=None):
        return audit_answer(QUESTION, answer, CATALOG if catalog is None else catalog,
                            account_id="synthetic", api_token="synthetic", post=post)

    def test_supported_candidate(self):
        post = review([row()])
        result = self.audit(ANSWER, post)
        self.assertTrue(result.approved)
        self.assertEqual(result.cited, ("W1",))
        self.assertIn("glm-4.7-flash", post.call_args.args[0])
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        post.assert_called_once()

    def test_unrelated_insurance_answer(self):
        post = review([row(verdict="unsupported")])
        self.assertFalse(self.audit("Directive (EU) 2019/520 regulates life insurance. [W1]", post).approved)

    def test_fake_link_and_id_are_blocked_without_reviewer(self):
        for candidate in (ANSWER.replace("[W1]", "[W9]"), ANSWER + " https://example.org/fake"):
            post = Mock()
            self.assertFalse(self.audit(candidate, post).approved)
            post.assert_not_called()

    def test_unknown_reviewer_source_and_fake_quote(self):
        for r in (row(source="W9"), row(quote="An invented quote that does not occur in the source.")):
            self.assertFalse(self.audit(ANSWER, review([r])).approved)

    def test_missing_or_mismatched_inline_citations(self):
        self.assertFalse(self.audit(ANSWER.replace(" [W1]", ""), review([row()])).approved)
        catalog = dict(CATALOG, W2=Evidence("W2", TEXT))
        self.assertFalse(self.audit(ANSWER, review([row(source="W2")]), catalog).approved)

    def test_no_partial_audit_or_duplicate_rows(self):
        candidate = ANSWER + "\nGermany transposed it by an invented act. [W1]"
        for rows in ([row()], [row(), row()]):
            self.assertFalse(self.audit(candidate, review(rows)).approved)

    def test_malformed_or_unavailable_fails_closed(self):
        post = review([], status=429)
        self.assertFalse(self.audit(ANSWER, post).approved)
        post = review([])
        post.return_value.json.return_value = {"result": {"response": "Looks fine."}}
        self.assertFalse(self.audit(ANSWER, post).approved)

    def test_numbered_claim_not_nonfactual(self):
        self.assertFalse(self.audit(ANSWER.replace(" [W1]", ""), review([row(verdict="nonfactual")])).approved)

    def test_no_evidence_no_network(self):
        post = Mock()
        self.assertFalse(self.audit(ANSWER, post, {}).approved)
        post.assert_not_called()
        self.assertTrue(answer_has_specific_claims(ANSWER))
        self.assertFalse(answer_has_specific_claims("Legal hierarchy distinguishes superior and subordinate norms."))

    def test_navigation_links_and_errors_are_not_evidence(self):
        bundle = ResearchBundle(evidence="HTTP 202")
        bundle.sources.append(ResearchSource("Entry only", URL, "entry_point", "Not retrieved"))
        self.assertEqual(catalog_for_turn(QUESTION, bundle, None), {})
        web = WebSearch(sources=[WebSource("Directive 2019/520", URL, TEXT)])
        self.assertEqual(list(catalog_for_turn(QUESTION, bundle, web)), ["W1"])


    def test_distinct_reviewer_failure_codes(self):
        import requests
        for status in (400, 401, 403, 429, 503):
            result = self.audit(ANSWER, review([], status=status))
            self.assertEqual(result.reason, f"reviewer_http_{status}")
        post = Mock(side_effect=requests.Timeout())
        self.assertEqual(self.audit(ANSWER, post).reason, "reviewer_timeout")
        post = review([])
        post.return_value.json.return_value = {"result": {"choices": [
            {"finish_reason": "length", "message": {"content": ""}}
        ]}}
        self.assertEqual(self.audit(ANSWER, post).reason, "reviewer_output_limit")
        post = review([])
        post.return_value.json.return_value = {"result": {}}
        self.assertEqual(self.audit(ANSWER, post).reason, "reviewer_empty_response")

    def test_source_only_fallback_contains_no_generated_claim(self):
        note = retrieved_excerpt_note(QUESTION, CATALOG)
        self.assertIn(TEXT, note)
        self.assertNotIn(ANSWER, note)
        self.assertIn("no verified analysis", note)
