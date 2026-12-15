"""Phase 6: bounded parallel execution and session-local stage checkpoints.

No Streamlit calls or persistent cache in workers. The caller owns all
session state and commits successful results in source order.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json

MAX_WORKERS=2
BATCH_ROWS=2

@dataclass(frozen=True)
class JobResult:
    key: str
    value: object=None
    error: Exception|None=None

def run_batch(jobs,worker,*,max_workers=MAX_WORKERS):
    jobs=list(jobs)
    if not 1<=max_workers<=MAX_WORKERS or len(jobs)>BATCH_ROWS:
        raise ValueError("Analysis concurrency budget exceeded.")
    keys=[key for key,_ in jobs]
    if len(set(keys))!=len(keys):
        raise ValueError("Duplicate batch job.")
    def execute(job):
        key,payload=job
        try:
            return JobResult(key,worker(payload))
        except Exception as exc:
            return JobResult(key,error=exc)
    if len(jobs)<=1 or max_workers==1:
        return [execute(j) for j in jobs]
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        return list(executor.map(execute,jobs))

def request_key(rules,data):
    """Exact prompt identity, not semantic similarity or approximate matching."""
    return hashlib.sha256(json.dumps([rules,data],ensure_ascii=False,
        sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()

def validated_stage(cache,rules,data,call,validate):
    """Retain only successfully validated stages. Caller's cache is row-local."""
    key=request_key(rules,data)
    if cache is not None and key in cache:
        return cache[key]
    result=validate(call(rules,data))
    if cache is not None:
        cache[key]=result
    return result
