"""Bounded Cloudflare -> Gemini text fallback for public legal content.

Only the known text-generation endpoint may fail over. Embeddings retain
their original backend/dimension. No secrets or raw remote errors are logged.
The existing legal validators still process every returned model response.
"""
from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
from threading import Lock,local
from time import time,monotonic,sleep
import hashlib
from math import ceil,isfinite
from zoneinfo import ZoneInfo
import re
import requests

from privacy_guard import scan_text_fields

GEMINI_MODEL="gemini-3.5-flash-lite"
CF_TEXT_URL=re.compile(r"https://api\.cloudflare\.com/client/v4/accounts/[^/]+/ai/run/@cf/google/gemma-4-26b-a4b-it")
GEMINI_ROOT="https://generativelanguage.googleapis.com/v1beta/models"
TEMPORARY={408,429,500,502,503,504}

class ProviderUnavailable(ValueError):
    """Safe user-facing service error, no provider payload or key."""
    def __init__(self,provider,code):
        self.provider=provider
        self.code=code
        super().__init__(provider+" service unavailable ("+code+").")

@dataclass(frozen=True)
class ModelResponse:
    status_code: int
    payload: dict
    def json(self):
        return self.payload

def cf_error_code(response):
    try:
        errors=response.json().get("errors",[])
        for error in errors:
            if isinstance(error,dict) and str(error.get("code","")) in {"3036","3040"}:
                return str(error["code"])
    except (ValueError,TypeError,AttributeError):
        pass
    return "HTTP_"+str(response.status_code)

def next_utc_day(now):
    t=datetime.fromtimestamp(now,tz=timezone.utc)
    return (t.replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)).timestamp()

def gemini_rate_limit(response,now):
    """Only use known quota categories and numeric retry metadata."""
    codes=set()
    delay=0.0
    try:
        details=response.json().get("error",{}).get("details",[])
        for item in details:
            if not isinstance(item,dict):
                continue
            kind=item.get("@type","")
            if kind=="type.googleapis.com/google.rpc.QuotaFailure":
                for violation in item.get("violations",[]):
                    if not isinstance(violation,dict):
                        continue
                    key=str(violation.get("quotaId",""))+" "+str(violation.get("quotaMetric",""))
                    key=key.casefold().replace("_","").replace("/","")
                    if "perday" in key or "daily" in key:
                        codes.add("DAILY_QUOTA")
                    elif "perminute" in key:
                        codes.add("TOKEN_RATE" if "token" in key else "REQUEST_RATE")
            elif kind=="type.googleapis.com/google.rpc.RetryInfo":
                raw=item.get("retryDelay","")
                if isinstance(raw,str) and re.fullmatch(r"\d+(?:\.\d+)?s",raw):
                    delay=max(delay,float(raw[:-1]))
    except (AttributeError,TypeError,ValueError,OverflowError):
        pass
    try:
        raw=response.headers.get("Retry-After","")
        if isinstance(raw,str) and raw.isdigit():
            delay=max(delay,float(raw))
    except (AttributeError,TypeError,ValueError,OverflowError):
        pass
    if "DAILY_QUOTA" in codes:
        local_now=datetime.fromtimestamp(now,ZoneInfo("America/Los_Angeles"))
        next_day=(local_now+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
        return "DAILY_QUOTA",next_day.timestamp()
    code=next(iter(codes)) if len(codes)==1 else "HTTP_429"
    if not isfinite(delay):
        delay=60
    return code,now+max(60,min(delay,86400))

def gemini_payload(payload):
    if not isinstance(payload,dict) or payload.get("stream") is not False:
        raise ValueError("Unsupported text-generation request.")
    messages=payload.get("messages")
    if not isinstance(messages,list) or not messages:
        raise ValueError("Missing text-generation messages.")
    system=[];contents=[]
    for message in messages:
        role=message.get("role");value=message.get("content")
        if not isinstance(value,str) or role not in {"system","user","assistant"}:
            raise ValueError("Unsupported text-generation message.")
        if role=="system":
            system.append(value)
        else:
            contents.append({"role":"model" if role=="assistant" else "user","parts":[{"text":value}]})
    if not contents:
        raise ValueError("Missing user content.")
    cap=payload.get("max_tokens",1200)
    if type(cap) is not int or not 1<=cap<=8192:
        raise ValueError("Unsupported generation limit.")
    result={"contents":contents,"generationConfig":{"maxOutputTokens":cap}}
    if system:
        result["systemInstruction"]={"parts":[{"text":"\n\n".join(system)}]}
    return result

def gemini_text(data):
    if not isinstance(data,dict):
        raise ProviderUnavailable("Gemini","INVALID_RESPONSE")
    candidates=data.get("candidates")
    if not isinstance(candidates,list) or not candidates or not isinstance(candidates[0],dict):
        raise ProviderUnavailable("Gemini","NO_COMPLETION")
    candidate=candidates[0]
    # Never accept a truncated, blocked, or otherwise incomplete completion.
    if candidate.get("finishReason")!="STOP":
        raise ProviderUnavailable("Gemini","INCOMPLETE_COMPLETION")
    content=candidate.get("content")
    parts=content.get("parts",[]) if isinstance(content,dict) else []
    if not isinstance(parts,list):
        raise ProviderUnavailable("Gemini","INVALID_RESPONSE")
    text="".join(p["text"] for p in parts if isinstance(p,dict)
                 and p.get("thought") is not True and isinstance(p.get("text"),str))
    if not text.strip():
        raise ProviderUnavailable("Gemini","NO_COMPLETION")
    return text

class GeminiPacer:
    """One process, one credential/model: space actual request starts.

    Serialise network calls as well as start times, so simultaneous Streamlit
    sessions cannot create a burst. Other apps and processes are not covered.
    """
    def __init__(self,*,clock=monotonic,sleeper=sleep):
        self._clock=clock
        self._sleep=sleeper
        self._lock=Lock()
        self._last=None
    def request(self,send):
        with self._lock:
            if self._last is not None:
                deadline=self._last+5.2
                remaining=deadline-self._clock()
                while remaining>0:
                    self._sleep(remaining)
                    remaining=deadline-self._clock()
            self._last=self._clock()
            return send()

_PACERS={}
_PACERS_LOCK=Lock()

def shared_gemini_pacer(key,model):
    identity=hashlib.sha256((key+"\0"+model).encode()).hexdigest()
    with _PACERS_LOCK:
        if identity not in _PACERS:
            _PACERS[identity]=GeminiPacer()
        return _PACERS[identity]

class TextFallback:
    def __init__(self,gemini_key="",*,model=GEMINI_MODEL,post=None,clock=time,pacer=None):
        if not re.fullmatch(r"gemini-[a-z0-9][a-z0-9.-]{0,79}",model):
            raise ValueError("Invalid Gemini model configuration.")
        self._gemini_key=gemini_key.strip()
        self.model=model
        self._post=post or requests.post
        self._clock=clock
        self._pacer=pacer
        self._lock=Lock()
        self._local=local()
        self._until=0.0
        self._reason=""
        self._gemini_until=0.0
        self._gemini_reason=""
        self._counts={"Cloudflare":0,"Gemini":0}
    def provider_used(self):
        return getattr(self._local,"provider","")
    @property
    def backup_configured(self):
        return bool(self._gemini_key)
    def snapshot(self):
        with self._lock:
            return {"provider_requests":dict(self._counts),"cloudflare_error":self._reason,
                    "cloudflare_paused":self._clock()<self._until,
                    "gemini_error":self._gemini_reason,"gemini_retry_after":max(0,ceil(self._gemini_until-self._clock()))}
    def _request(self,provider,url,**kwargs):
        with self._lock:
            self._counts[provider]+=1
        self._local.provider=provider
        return self._post(url,**kwargs)
    def _pause(self,reason):
        now=self._clock()
        until=next_utc_day(now) if reason=="3036" else now+60
        with self._lock:
            self._until=max(self._until,until)
            self._reason=reason
    def _gemini(self,payload,timeout):
        with self._lock:
            if self._clock()<self._gemini_until:
                raise ProviderUnavailable("Gemini",self._gemini_reason)
        # Screen the original prompts again before transmitting to the
        # second provider. Never forward Cloudflare headers or credentials.
        data=gemini_payload(payload)
        import json
        if scan_text_fields(json.dumps(data,ensure_ascii=False),public_legal=True).blocked:
            raise ValueError("Public legal content screening failed.")
        def send():
            with self._lock:
                if self._clock()<self._gemini_until:
                    raise ProviderUnavailable("Gemini",self._gemini_reason)
            return self._request("Gemini",f"{GEMINI_ROOT}/{self.model}:generateContent",
                headers={"x-goog-api-key":self._gemini_key,"Content-Type":"application/json"},
                json=data,timeout=timeout,allow_redirects=False)
        # A temporary service outage is not a legal-analysis failure.
        # Retry once, through the same rate limiter; never retry quota or
        # permanent errors here, and never accept incomplete completions.
        for attempt in range(2):
            try:
                response=self._pacer.request(send) if self._pacer is not None else send()
            except (requests.exceptions.Timeout,requests.exceptions.ConnectionError):
                if attempt==0 and self._pacer is not None:
                    continue
                raise ProviderUnavailable("Gemini","NETWORK") from None
            except requests.exceptions.RequestException:
                raise ProviderUnavailable("Gemini","NETWORK") from None
            if response.status_code not in {500,502,503,504} or attempt or self._pacer is None:
                break
        if response.status_code==429:
            code,until=gemini_rate_limit(response,self._clock())
            with self._lock:
                self._gemini_until=max(self._gemini_until,until)
                self._gemini_reason=code
            raise ProviderUnavailable("Gemini",code)
        if response.status_code!=200:
            raise ProviderUnavailable("Gemini","HTTP_"+str(response.status_code))
        try:
            text=gemini_text(response.json())
        except (ValueError,TypeError) as exc:
            if isinstance(exc,ProviderUnavailable): raise
            raise ProviderUnavailable("Gemini","INVALID_RESPONSE") from None
        return ModelResponse(200,{"success":True,"result":{"response":text}})
    def __call__(self,url,**kwargs):
        # Never redirect embeddings, authentication failures, content
        # refusals, or arbitrary requests to a different provider.
        if not CF_TEXT_URL.fullmatch(url):
            return self._request("Cloudflare",url,**kwargs)
        with self._lock:
            paused=self._clock()<self._until
            reason=self._reason
        if not paused:
            try:
                response=self._request("Cloudflare",url,**kwargs)
            except (requests.exceptions.Timeout,requests.exceptions.ConnectionError):
                reason="NETWORK"
                self._pause(reason)
            except requests.exceptions.RequestException:
                raise ProviderUnavailable("Cloudflare","NETWORK") from None
            else:
                if response.status_code not in TEMPORARY:
                    return response
                reason=cf_error_code(response)
                self._pause(reason)
        if not self._gemini_key:
            raise ProviderUnavailable("Cloudflare",reason or "UNAVAILABLE")
        return self._gemini(kwargs.get("json"),kwargs.get("timeout",90))

def service_message(error,language="sq"):
    if not isinstance(error,ProviderUnavailable):
        return None
    if error.provider=="Gemini" and error.code in {"DAILY_QUOTA","TOKEN_RATE","REQUEST_RATE","HTTP_429"}:
        labels={"DAILY_QUOTA":("daily quota","kuota ditore"),"TOKEN_RATE":("input token rate","kufiri i tokenëve në minutë"),"REQUEST_RATE":("request rate","kufiri i kërkesave në minutë"),"HTTP_429":("rate limit or capacity (exact cause unknown)","kufizim kuote ose kapaciteti (shkaku i saktë i pakonfirmuar)")}
        label=labels[error.code][0 if language=="en" else 1]
        return ("Gemini: "+label+". Completed work remains in this session." if language=="en" else "Gemini: "+label+". Puna e përfunduar ruhet në këtë sesion.")
    if language=="en":
        return f"{error.provider}: {error.code}. Completed work remains in this session."
    if error.provider=="Cloudflare" and error.code=="3036":
        return "Cloudflare: kuota ditore është konsumuar (3036). Konfiguro GEMINI_API_KEY për modelin rezervë. Puna e përfunduar ruhet në këtë sesion."
    if error.provider=="Cloudflare" and error.code=="3040":
        return "Cloudflare: kapaciteti është përkohësisht i zënë (3040). Konfiguro GEMINI_API_KEY për modelin rezervë. Puna e përfunduar ruhet në këtë sesion."
    return f"{error.provider}: {error.code}. Puna e përfunduar ruhet në këtë sesion."


def session_transport(state,secrets):
    """Called on the Streamlit thread; reusable across all ToC stages."""
    import hashlib
    def secret(name):
        try:
            value=secrets.get(name,"")
            return value.strip() if isinstance(value,str) else ""
        except Exception:
            return ""
    key=secret("GEMINI_API_KEY") or secret("GOOGLE_API_KEY")
    model=secret("GEMINI_MODEL") or GEMINI_MODEL
    # A digest only, never expose credentials or store them in diagnostics.
    identity=hashlib.sha256(("v4\0"+model+"\0"+key+"\0"+secret("CLOUDFLARE_ACCOUNT_ID")+"\0"+
                             secret("CLOUDFLARE_API_TOKEN")).encode()).hexdigest()
    if state.get("toc_ai_transport_identity")!=identity or "toc_ai_transport" not in state:
        state["toc_ai_transport"]=TextFallback(key,model=model,pacer=shared_gemini_pacer(key,model) if key else None)
        state["toc_ai_transport_identity"]=identity
    return state["toc_ai_transport"]


def provider_caption(router,language="sq"):
    stats=router.snapshot()
    if stats["provider_requests"]["Gemini"]:
        return ("Gemini backup used in this session." if language=="en" else
                "Gemini është përdorur si model rezervë në këtë sesion.")
    if router.backup_configured:
        return ("Gemini backup configured (live access not yet verified)." if language=="en" else
                "Gemini rezervë i konfiguruar (aksesi real ende i paverifikuar).")
    return ("Gemini backup not configured: add GEMINI_API_KEY in Streamlit Secrets." if language=="en" else
            "Gemini rezervë i pakonfiguruar: shto GEMINI_API_KEY në Streamlit Secrets.")
