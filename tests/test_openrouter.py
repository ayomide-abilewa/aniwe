"""The OpenRouter request loop, with `requests.post` faked out.

No network. Each test hands the loop a scripted list of responses and asserts which
model ended up answering — because "which model answered" is the difference between
a booth that names Nezuko and one that says "an anime girl".
"""

import pytest

from aniwe import backends, vision
from aniwe.vision import VISION_MODELS, _openrouter


class FakeResponse:
    def __init__(self, status_code=200, body=None, text=""):
        self.status_code = status_code
        self._body = body if body is not None else {}
        self.text = text

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def ok(content="{}"):
    return FakeResponse(200, {"choices": [{"message": {"content": content}}]})


def err(status, message="nope"):
    return FakeResponse(status, {"error": {"message": message}})


@pytest.fixture
def scripted(monkeypatch):
    """Queue up responses; record the model each call asked for."""
    calls = []

    def run(responses):
        queue = list(responses)

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(json["model"])
            return queue.pop(0) if queue else err(500)

        monkeypatch.setattr(vision.requests, "post", fake_post)
        return calls

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    # Never actually sleep in the retry path — the suite must stay about a second.
    monkeypatch.setattr(vision.time, "sleep", lambda _s: None)
    # Keep the cloud-cooldown global from leaking between tests.
    monkeypatch.setattr(backends, "_cloud_down_until", 0.0)
    return run


def payload():
    return {"messages": [{"role": "user", "content": "hi"}]}


def test_first_model_answers_and_is_remembered(scripted):
    calls = scripted([ok('{"a": 1}')])
    assert _openrouter(payload(), 10) == '{"a": 1}'
    assert calls == [VISION_MODELS[0]]
    assert vision.last_model == VISION_MODELS[0]


def test_transient_error_retries_the_same_model_before_falling_through(scripted):
    """Bug 5: a single 503 on the best recogniser used to silently demote the visitor
    to a weaker model that scores fine and misses the character name."""
    calls = scripted([err(503), ok('{"a": 1}')])
    assert _openrouter(payload(), 10) == '{"a": 1}'
    assert calls == [VISION_MODELS[0], VISION_MODELS[0]]


def test_a_persistent_transient_error_eventually_moves_on(scripted):
    calls = scripted([err(503), err(503), ok('{"a": 1}')])
    assert _openrouter(payload(), 10) == '{"a": 1}'
    assert calls[:2] == [VISION_MODELS[0], VISION_MODELS[0]]
    assert calls[2] == VISION_MODELS[1]


def test_model_level_error_does_not_retry_the_same_model(scripted):
    """A 404 means wrong model, not a blip. Retrying it just wastes the visitor's time."""
    calls = scripted([err(404), ok('{"a": 1}')])
    assert _openrouter(payload(), 10) == '{"a": 1}'
    assert calls == [VISION_MODELS[0], VISION_MODELS[1]]


def test_no_credit_fails_immediately_with_actionable_advice(scripted):
    calls = scripted([err(402, "insufficient credits")])
    with pytest.raises(RuntimeError, match="no credit"):
        _openrouter(payload(), 10)
    assert len(calls) == 1, "an empty account is not worth retrying three more models"


def test_no_credit_puts_the_cloud_in_cooldown(scripted):
    scripted([err(402)])
    with pytest.raises(RuntimeError):
        _openrouter(payload(), 10)
    assert not backends.cloud_available()


def test_a_retired_slug_suggestion_is_followed(scripted):
    """OpenRouter names the replacement in the error body. Take it."""
    calls = scripted(
        [
            err(404, "This model is unavailable for free. use this slug instead: vendor/new-model"),
            err(404),
            err(404),
            err(404),
            ok('{"a": 1}'),
        ]
    )
    assert _openrouter(payload(), 10) == '{"a": 1}'
    assert calls[-1] == "vendor/new-model"


def test_network_failure_stops_immediately_and_trips_the_cooldown(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(backends, "_cloud_down_until", 0.0)
    attempts = []

    def dead(url, headers=None, json=None, timeout=None):
        attempts.append(json["model"])
        raise vision.requests.RequestException("connection reset")

    monkeypatch.setattr(vision.requests, "post", dead)
    with pytest.raises(RuntimeError, match="Could not reach OpenRouter"):
        _openrouter(payload(), 10)
    assert len(attempts) == 1, "a dead connection is not the model's fault"
    assert not backends.cloud_available()


def test_missing_api_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        _openrouter(payload(), 10)


def test_http_200_with_an_error_body_is_treated_as_a_failure(scripted):
    """The free tier does this on rate limits and cold starts. Left alone it surfaces
    as a bare KeyError and never trips the offline fallback."""
    calls = scripted([FakeResponse(200, {"error": {"message": "rate limited"}}), ok('{"a": 1}')])
    assert _openrouter(payload(), 10) == '{"a": 1}'
    assert len(calls) == 2


def test_every_model_failing_reports_all_the_reasons(scripted):
    scripted([err(404, f"reason-{i}") for i in range(20)])
    with pytest.raises(RuntimeError) as excinfo:
        _openrouter(payload(), 10)
    message = str(excinfo.value)
    assert "check_models.py" in message
    assert "reason-0" in message, "the per-model reasons are the whole debugging story"
