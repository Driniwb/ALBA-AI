"""Offline integration checks for the Gemini fallback. No live API calls."""
import unittest
from unittest.mock import Mock,patch
import requests
from toc_ai_fallback import (TextFallback,ProviderUnavailable,service_message,
                             GEMINI_MODEL,session_transport)
from toc_translation import translate_unit
from toc_builder import Provision
from toc_analysis import _model

URL="https://api.cloudflare.com/client/v4/accounts/test/ai/run/@cf/google/gemma-4-26b-a4b-it"
BODY={"messages":[{"role":"system","content":"Translate accurately."},
                  {"role":"user","content":"The authority shall inspect."}],
      "max_tokens":1000,"stream":False,"chat_template_kwargs":{"enable_thinking":False}}

def response(status,data):
    r=Mock(status_code=status)
    r.json.return_value=data
    return r

def cf_error(code):
    return response(429,{"success":False,"errors":[{"code":code}]})

def gemini(text="Autoriteti kryen kontrolle.",finish="STOP"):
    return response(200,{"candidates":[{"finishReason":finish,"content":{"parts":[{"text":text}]}}]})

def call(router):
    return router(URL,headers={"Authorization":"Bearer test-cloudflare"},json=BODY,timeout=90)

class FallbackTests(unittest.TestCase):
    def test_healthy_cloudflare_remains_primary(self):
        post=Mock(return_value=response(200,{"result":{"response":"primary"}}))
        router=TextFallback("test-google",post=post)
        self.assertEqual(call(router).json()["result"]["response"],"primary")
        self.assertEqual(post.call_count,1)
        self.assertEqual(router.provider_used(),"Cloudflare")

    def test_capacity_fallback_and_credential_isolation(self):
        post=Mock(side_effect=[cf_error(3040),gemini(),gemini()])
        router=TextFallback("test-google",post=post,clock=lambda:100)
        for _ in range(2):
            self.assertEqual(call(router).json()["result"]["response"],"Autoriteti kryen kontrolle.")
        self.assertEqual(post.call_count,3)
        self.assertEqual(router.provider_used(),"Gemini")
        self.assertEqual(router.snapshot()["cloudflare_error"],"3040")
        second=post.call_args_list[1]
        self.assertIn(GEMINI_MODEL+":generateContent",second.args[0])
        self.assertEqual(second.kwargs["headers"]["x-goog-api-key"],"test-google")
        self.assertNotIn("Authorization",second.kwargs["headers"])
        self.assertEqual(second.kwargs["json"]["systemInstruction"]["parts"][0]["text"],"Translate accurately.")
        self.assertEqual(second.kwargs["json"]["contents"][0]["parts"][0]["text"],BODY["messages"][1]["content"])
        self.assertEqual(second.kwargs["json"]["generationConfig"]["maxOutputTokens"],1000)
        self.assertFalse(second.kwargs["allow_redirects"])

    def test_quota_error_without_fallback_is_distinguished(self):
        router=TextFallback(post=Mock(return_value=cf_error(3036)),clock=lambda:100)
        with self.assertRaises(ProviderUnavailable) as ctx:
            call(router)
        self.assertEqual(ctx.exception.code,"3036")
        self.assertIn("kuota ditore",service_message(ctx.exception))

    def test_primary_recovers_after_cooldown(self):
        clock=[100]
        post=Mock(side_effect=[cf_error(3040),gemini(),response(200,{"result":{"response":"back"}})])
        router=TextFallback("test-google",post=post,clock=lambda:clock[0])
        call(router)
        clock[0]=161
        self.assertEqual(call(router).json()["result"]["response"],"back")

    def test_nontransient_errors_and_embeddings_never_redirect(self):
        post=Mock(side_effect=[response(403,{}),cf_error(3040)])
        router=TextFallback("test-google",post=post)
        self.assertEqual(call(router).status_code,403)
        self.assertEqual(router(URL.replace("@cf/google/gemma-4-26b-a4b-it","@cf/baai/bge-m3"),
                                json={"text":["a"]},timeout=90).status_code,429)
        self.assertEqual(post.call_count,2)

    def test_incomplete_google_result_is_not_accepted(self):
        router=TextFallback("test-google",post=Mock(side_effect=[cf_error(3040),gemini(finish="MAX_TOKENS")]))
        with self.assertRaises(ProviderUnavailable) as ctx:
            call(router)
        self.assertEqual(ctx.exception.code,"INCOMPLETE_COMPLETION")

    def test_google_429_stops_without_loop(self):
        post=Mock(side_effect=[cf_error(3040),response(429,{})])
        router=TextFallback("test-google",post=post)
        with self.assertRaises(ProviderUnavailable) as ctx:
            call(router)
        self.assertEqual(ctx.exception.provider,"Gemini")
        self.assertEqual(post.call_count,2)

    def test_gemini_quota_cooldown_blocks_repeated_requests(self):
        limited=response(429,{"error":{"details":[
            {"@type":"type.googleapis.com/google.rpc.QuotaFailure","violations":[
                {"quotaId":"GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]},
            {"@type":"type.googleapis.com/google.rpc.RetryInfo","retryDelay":"90s"}]}})
        clock=[100]
        post=Mock(side_effect=[cf_error(3036),limited,gemini()])
        router=TextFallback("test-google",post=post,clock=lambda:clock[0])
        for _ in range(2):
            with self.assertRaises(ProviderUnavailable) as ctx:
                call(router)
            self.assertEqual(ctx.exception.code,"REQUEST_RATE")
        self.assertEqual(post.call_count,2)
        self.assertEqual(router.snapshot()["gemini_retry_after"],90)
        clock[0]=191
        self.assertEqual(call(router).status_code,200)
        self.assertEqual(post.call_count,3)

    def test_daily_quota_is_not_a_minute_limit(self):
        from toc_ai_fallback import gemini_rate_limit
        limited=response(429,{"error":{"details":[
            {"@type":"type.googleapis.com/google.rpc.QuotaFailure","violations":[
                {"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}})
        code,until=gemini_rate_limit(limited,100)
        self.assertEqual(code,"DAILY_QUOTA")
        self.assertGreater(until,160)

    def test_network_error_uses_reserve(self):
        router=TextFallback("test-google",post=Mock(side_effect=[requests.exceptions.Timeout(),gemini()]))
        self.assertEqual(call(router).status_code,200)

    def test_content_screening_blocks_second_provider(self):
        post=Mock(return_value=cf_error(3040))
        router=TextFallback("test-google",post=post)
        with patch("toc_ai_fallback.scan_text_fields",return_value=Mock(blocked=True)):
            with self.assertRaises(ValueError):
                call(router)
        self.assertEqual(post.call_count,1)

    def test_translation_and_structured_model_use_same_transport(self):
        post=Mock(side_effect=[cf_error(3040),gemini(),
                               gemini('{"requirements":[]}')])
        router=TextFallback("test-google",post=post)
        result,_=translate_unit(Provision("1","The authority shall inspect."),"test","test",post=router)
        self.assertEqual(result,"Autoriteti kryen kontrolle.")
        self.assertEqual(_model(BODY["messages"],"test","test",router),{"requirements":[]})
        self.assertEqual(post.call_count,3)

    def test_gemini_503_retries_once_with_pacing(self):
        from toc_ai_fallback import GeminiPacer
        clock=[0.]
        starts=[]
        def sleeper(seconds):
            clock[0]+=seconds
        pacer=GeminiPacer(clock=lambda:clock[0],sleeper=sleeper)
        replies=iter([response(503,{}),gemini()])
        def post(url,**kwargs):
            if url==URL:
                return cf_error(3040)
            starts.append(clock[0])
            return next(replies)
        router=TextFallback("test-google",post=post,clock=lambda:100,pacer=pacer)
        self.assertEqual(call(router).status_code,200)
        self.assertEqual(len(starts),2)
        self.assertGreaterEqual(starts[1]-starts[0],5.2)

    def test_gemini_persistent_503_stops_after_two_attempts(self):
        from toc_ai_fallback import GeminiPacer
        clock=[0.]
        def sleeper(seconds):
            clock[0]+=seconds
        pacer=GeminiPacer(clock=lambda:clock[0],sleeper=sleeper)
        post=Mock(side_effect=[cf_error(3040),response(503,{}),response(503,{})])
        router=TextFallback("test-google",post=post,pacer=pacer)
        with self.assertRaises(ProviderUnavailable) as ctx:
            call(router)
        self.assertEqual(ctx.exception.code,"HTTP_503")
        self.assertEqual(post.call_count,3)

    def test_pacer_spaces_requests_across_routers(self):
        from toc_ai_fallback import GeminiPacer
        clock=[0.]
        starts=[]
        def sleeper(seconds):
            clock[0]+=seconds
        pacer=GeminiPacer(clock=lambda:clock[0],sleeper=sleeper)
        def post(url,**kwargs):
            if url==URL:
                return cf_error(3040)
            starts.append(clock[0])
            return gemini()
        routers=[TextFallback("test-google",post=post,clock=lambda:100,pacer=pacer)
                 for _ in range(2)]
        for i in range(24):
            self.assertEqual(call(routers[i%2]).status_code,200)
        self.assertEqual(len(starts),24)
        self.assertTrue(all(b-a>=5.199999 for a,b in zip(starts,starts[1:])))
        self.assertTrue(all(sum(t<=x<t+60 for x in starts)<=12 for t in starts))

    def test_session_transport_shares_pacer_for_same_credentials(self):
        a=session_transport({},{"GEMINI_API_KEY":"test-shared"})
        b=session_transport({},{"GEMINI_API_KEY":"test-shared"})
        c=session_transport({},{"GEMINI_API_KEY":"test-other"})
        self.assertIs(a._pacer,b._pacer)
        self.assertIsNot(a._pacer,c._pacer)

    def test_session_reuses_router_and_accepts_google_key_alias(self):
        state={}
        a=session_transport(state,{"GOOGLE_API_KEY":"test-google"})
        b=session_transport(state,{"GOOGLE_API_KEY":"test-google"})
        self.assertIs(a,b)
        self.assertIsNot(a,session_transport(state,{"GOOGLE_API_KEY":"new-test-google"}))

if __name__=="__main__":unittest.main()
