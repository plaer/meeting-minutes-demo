"""LLM 客户端容错：模型偶发坏 JSON 时不能第一次就让用户吃 50202。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.services.llm.client import LLMClient, _retry_delay, _retry_after_seconds
from app.services.llm import client as llm_client


def _completion(content: str, finish_reason: str = "stop") -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content),
                finish_reason=finish_reason,
            )
        ],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=10, total_tokens=20),
    )


def _client(monkeypatch: pytest.MonkeyPatch) -> LLMClient:
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_max_retries", 1)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _: None)
    return LLMClient()


def test_bad_json_retries_with_correction(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch)
    seen: list[list[dict]] = []

    def fake_request(messages: list[dict]) -> SimpleNamespace:
        seen.append(messages)
        if len(seen) == 1:
            return _completion("这不是 JSON")
        return _completion(
            '{"summary":"ok","decisions":[],"open_issues":[],"action_items":[]}'
        )

    monkeypatch.setattr(client, "_request", fake_request)
    reply = client.chat_messages([{"role": "user", "content": "原文"}], fixture_content="原文")

    assert reply.attempts == 2
    assert reply.data["summary"] == "ok"
    # 第二次请求必须带上纠偏提示，而不是把同一份坏输出重放
    assert "不是合法 JSON" in seen[1][-1]["content"]


def test_bad_json_twice_gives_actionable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch)
    monkeypatch.setattr(client, "_request", lambda _: _completion("还是不是 JSON"))

    with pytest.raises(AppError) as excinfo:
        client.chat_messages([{"role": "user", "content": "原文"}], fixture_content="原文")

    assert excinfo.value.code == ErrorCode.LLM_BAD_OUTPUT
    assert "连续返回" in excinfo.value.message


def test_request_sends_top_p(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch)
    captured: dict = {}
    client._client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=lambda **kwargs: captured.update(kwargs))
        )
    )

    client._request([{"role": "user", "content": "原文"}])

    assert captured["top_p"] == settings.llm_top_p
    assert captured["temperature"] == settings.llm_temperature


def test_retry_after_header_is_respected() -> None:
    exc = SimpleNamespace(response=SimpleNamespace(headers={"retry-after": "7"}))
    assert _retry_after_seconds(exc) == 7.0
    assert _retry_delay(exc, 1) == 7.0


def test_retry_delay_has_exponential_backoff_and_jitter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_client.random, "uniform", lambda _a, _b: 0.25)
    assert _retry_delay(None, 1) == 1.25
    assert _retry_delay(None, 2) == 2.25
    assert _retry_delay(None, 4) == 4.25


def test_truncated_output_is_treated_as_bad_output(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch)
    calls = {"n": 0}

    def fake_request(messages: list[dict]) -> SimpleNamespace:
        calls["n"] += 1
        if calls["n"] == 1:
            return _completion(
                '{"summary":"被截断", "decisions":[]',
                finish_reason="length",
            )
        return _completion(
            '{"summary":"ok","decisions":[],"open_issues":[],"action_items":[]}'
        )

    monkeypatch.setattr(client, "_request", fake_request)
    reply = client.chat_messages([{"role": "user", "content": "原文"}], fixture_content="原文")

    assert reply.attempts == 2
    assert reply.data["summary"] == "ok"
