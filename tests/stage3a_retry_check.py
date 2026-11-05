import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""
stage3a_retry_check.py
----------------------
Offline tests for transient Gemini API retries and exponential backoff.
Uses fake SDK responses and does not make network or Gemini calls.

    python -m tests.stage3a_retry_check
"""
import sys
import types


class APIError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class FakeModels:
    def __init__(self):
        self.responses = []
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


fake_models = FakeModels()
genai = types.ModuleType("google.genai")
genai.Client = lambda **kwargs: types.SimpleNamespace(models=fake_models)
google = types.ModuleType("google")
google.__path__ = []
google.genai = genai
sys.modules["google"] = google
sys.modules["google.genai"] = genai

config = types.ModuleType("config")
config.GEMINI_API_KEY = "offline-test-key"
config.GEMINI_MODEL = "offline-test-model"
sys.modules["config"] = config
sys.modules["alip.config"] = config

models = types.ModuleType("models")
models.AviationLeadershipMove = object
sys.modules["models"] = models
sys.modules["alip.ai.models"] = models

prompts = types.ModuleType("prompts")
prompts.build_headline_extraction_prompt = lambda *_: ""
prompts.build_linkedin_extraction_prompt = lambda *_: ""
prompts.build_linkedin_batch_prompt = lambda *_: ""
sys.modules["prompts"] = prompts
sys.modules["alip.ai.prompts"] = prompts

from alip.ai import ai_client  # noqa: E402

results = []


def check(label, ok):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")


def run_failures(errors):
    fake_models.responses = list(errors)
    fake_models.calls = 0
    delays = []
    original_sleep = ai_client.time.sleep
    ai_client.time.sleep = delays.append
    try:
        try:
            ai_client._call_gemini_with_retry("offline prompt")
        except Exception as error:
            return fake_models.calls, delays, error
        return fake_models.calls, delays, None
    finally:
        ai_client.time.sleep = original_sleep


print("\n1. TRANSIENT GEMINI ERRORS")
for label, error in (
    ("503 UNAVAILABLE", APIError(503, "UNAVAILABLE")),
    ("429 RESOURCE_EXHAUSTED", APIError(429, "RESOURCE_EXHAUSTED")),
    ("network timeout", TimeoutError("request timed out")),
):
    calls, delays, raised = run_failures([error] * ai_client._MAX_RETRIES)
    check(f"{label} retries three times then raises",
          calls == 3 and delays == [15, 15] and raised is error)

calls, delays, raised = run_failures(
    [APIError(503, "UNAVAILABLE")] * ai_client._MAX_RETRIES
)
check("repeated 503 failures stay within the API retry policy",
      calls == 3 and delays == [15, 15] and raised is not None)

print("\n2. SUCCESS AFTER RETRY AND PERMANENT ERROR")
fake_models.responses = [
    APIError(503, "UNAVAILABLE"),
    APIError(429, "RESOURCE_EXHAUSTED"),
    types.SimpleNamespace(text="ok"),
]
fake_models.calls = 0
delays = []
original_sleep = ai_client.time.sleep
ai_client.time.sleep = delays.append
try:
    response = ai_client._call_gemini_with_retry("offline prompt")
finally:
    ai_client.time.sleep = original_sleep
check("a later success returns its response with 15-second retry delays",
      response.text == "ok" and fake_models.calls == 3 and delays == [15, 15])

calls, delays, raised = run_failures([APIError(400, "bad request")])
check("permanent 400 is not retried", calls == 1 and not delays and raised is not None)

print(f"\n{sum(results)}/{len(results)} checks passed.")
if not all(results):
    raise SystemExit(1)

