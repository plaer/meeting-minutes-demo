"""LLM 客户端：OpenAI 兼容协议 + 重试 + 宽松 JSON 解析。

为什么不直接依赖 SDK 的 `response_format={"type":"json_object"}`：
不同网关对 response_format / json_schema 的支持不一致，遇到 400 就自动
降级为纯文本再试一次，换个 base_url 也不会整条链路挂掉。
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from openai import APIStatusError, OpenAI

from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.services.llm import prompts

logger = logging.getLogger("app.llm")

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


@dataclass
class LLMReply:
    data: dict[str, Any]
    duration_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    raw: str = ""
    attempts: int = 1
    meta: dict[str, Any] = field(default_factory=dict)


def _strip_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = _FENCE.sub("", text)
    return text.strip()


def parse_json(raw: str) -> dict[str, Any]:
    """尽量把模型输出解析成 dict；失败抛 `LLM_BAD_OUTPUT`。"""
    text = _strip_fence(raw)
    if not text:
        raise AppError(ErrorCode.LLM_BAD_OUTPUT, "模型返回空内容", detail="empty response")

    candidates = [text]
    left, right = text.find("{"), text.rfind("}")
    if 0 <= left < right:
        candidates.append(text[left : right + 1])

    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return value[0]

    # 容忍尾随逗号这类常见坏格式，再试一次
    repaired = re.sub(r",\s*([}\]])", r"\1", text)
    left, right = repaired.find("{"), repaired.rfind("}")
    if 0 <= left < right:
        try:
            value = json.loads(repaired[left : right + 1])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass

    raise AppError(
        ErrorCode.LLM_BAD_OUTPUT,
        "模型输出不是合法 JSON",
        detail=f"raw_head={text[:120]}",
    )


def _retry_after_seconds(exc: Exception | None) -> float | None:
    """读取 429/503 的 Retry-After；支持秒数与 HTTP 日期两种写法。"""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        pass
    try:
        when = parsedate_to_datetime(str(raw))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _retry_delay(exc: Exception | None, attempts: int) -> float:
    """指数退避 + 抖动；服务端明确给了 Retry-After 就按它来。"""
    retry_after = _retry_after_seconds(exc)
    if retry_after is not None:
        return min(retry_after, 15.0)
    return min(2 ** max(attempts - 1, 0), 4) + random.uniform(0, 0.5)


class LLMClient:
    """同步客户端。抽取是重操作，异步化收益不大，先保证行为可预期。"""

    def __init__(self) -> None:
        self.provider = (settings.llm_provider or "mock").lower()
        self.model = settings.llm_model
        self._client: OpenAI | None = None
        self._json_object_supported = not settings.llm_use_json_schema

    def _openai(self) -> OpenAI:
        if self._client is None:
            if not settings.llm_api_key:
                raise AppError(
                    ErrorCode.LLM_UNAVAILABLE,
                    "模型服务未配置，请联系管理员",
                )
            self._client = OpenAI(
                api_key=settings.llm_api_key,
                base_url=settings.llm_base_url,
                timeout=settings.llm_timeout,
                max_retries=0,
            )
        return self._client

    # ------------------------------------------------------------ 对外入口

    def chat_json(
        self,
        *,
        title: str,
        meeting_date: str,
        participants: list[str],
        content: str,
        chunk: tuple[int, int] | None = None,
        repair: bool = False,
        summary_limit: int = 150,
    ) -> LLMReply:
        messages = prompts.build_messages(
            title=title,
            meeting_date=meeting_date,
            participants=participants,
            content=content,
            chunk=chunk,
            summary_limit=summary_limit,
        )
        if repair:
            messages.append({"role": "user", "content": prompts.REPAIR_PROMPT})
        return self.chat_messages(messages, fixture_content=content)

    def chat_messages(self, messages: list[dict], *, fixture_content: str) -> LLMReply:
        """通用 JSON 对话入口（T2 的项目分析走这里）。

        `fixture_content` 是离线夹具的哈希依据：测试与断网演示按它回放，
        不依赖提示词文本，改提示词不会把夹具一起改坏。
        """
        if self.provider == "mock":
            return self._mock(fixture_content)

        started = time.perf_counter()
        attempts = 0
        last_error: Exception | None = None
        retry_messages = messages

        for attempt in range(settings.llm_max_retries + 1):
            attempts = attempt + 1
            try:
                completion = self._request(retry_messages)
                duration = int((time.perf_counter() - started) * 1000)
                return self._to_reply(completion, duration, attempts)
            except APIStatusError as exc:
                status = getattr(exc, "status_code", 0)
                if status == 400 and self._json_object_supported:
                    # 网关不支持 response_format：关掉再试，不消耗重试次数
                    self._json_object_supported = False
                    logger.warning("网关不支持 response_format，已降级为纯文本 JSON")
                    attempts -= 1
                    continue
                if status in (401, 403):
                    logger.error("模型鉴权失败（HTTP %s）：%s", status, exc)
                    raise AppError(
                        ErrorCode.LLM_UNAVAILABLE,
                        "模型服务鉴权失败，请联系管理员检查配置",
                        detail=f"HTTP {status}",
                    ) from exc
                if status == 429 or status >= 500:
                    last_error = exc
                else:
                    raise AppError(
                        ErrorCode.LLM_UNAVAILABLE,
                        f"模型接口返回异常（HTTP {status}）",
                        detail=str(exc)[:200],
                    ) from exc
            except AppError as exc:
                # 模型偶发吐出不完整 JSON 时，带一句纠偏提示再试，而不是让用户
                # 第一次点击就吃 50202。鉴权/配置类错误不重试。
                if exc.code == ErrorCode.LLM_BAD_OUTPUT:
                    last_error = exc
                    if attempt < settings.llm_max_retries:
                        retry_messages = messages + [
                            {
                                "role": "user",
                                "content": (
                                    "上一次输出不是合法 JSON。请只输出一个完整 JSON 对象，"
                                    "不要 Markdown、不要解释，确保所有括号闭合。"
                                ),
                            }
                        ]
                        logger.warning("模型输出不合法（第 %d 次），带纠偏提示重试", attempts)
                    else:
                        break
                else:
                    raise
            except Exception as exc:  # 超时、连接失败、限流等，统一按可重试处理
                last_error = exc
                logger.warning("模型调用失败（第 %d 次）：%s", attempts, exc)

            time.sleep(_retry_delay(last_error, attempts))

        if isinstance(last_error, AppError) and last_error.code == ErrorCode.LLM_BAD_OUTPUT:
            raise AppError(
                ErrorCode.LLM_BAD_OUTPUT,
                "模型连续返回无法解析的内容，请重试",
                detail=last_error.detail,
            ) from last_error
        raise AppError(
            ErrorCode.LLM_UNAVAILABLE,
            "模型服务暂时不可用，请稍后重试或检查网络",
            detail=f"{type(last_error).__name__}: {str(last_error)[:200]}" if last_error else "",
        )

    # ------------------------------------------------------------ 内部实现

    def _request(self, messages: list[dict]) -> Any:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": settings.llm_temperature,
            "top_p": settings.llm_top_p,
            "max_tokens": settings.llm_max_tokens,
        }
        if self._json_object_supported:
            payload["response_format"] = {"type": "json_object"}
        if settings.llm_log_payloads:
            limit = settings.llm_log_max_chars or 3000
            logger.info("LLM 请求：%s", json.dumps(messages, ensure_ascii=False)[:limit])
        return self._openai().chat.completions.create(**payload)

    def _to_reply(self, completion: Any, duration: int, attempts: int) -> LLMReply:
        choice = completion.choices[0]
        raw = choice.message.content or ""
        finish_reason = getattr(choice, "finish_reason", "") or ""
        if finish_reason == "length":
            raise AppError(
                ErrorCode.LLM_BAD_OUTPUT,
                "模型输出被截断（finish_reason=length）",
                detail=f"finish_reason={finish_reason}, raw_tail={raw[-80:]}",
            )
        if settings.llm_log_payloads:
            logger.info("LLM 响应(%dms)：%s", duration, raw[:3000])
        usage = getattr(completion, "usage", None)
        data = parse_json(raw)
        return LLMReply(
            data=data,
            duration_ms=duration,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            total_tokens=getattr(usage, "total_tokens", 0) or 0,
            raw=raw,
            attempts=attempts,
            meta={"model": self.model, "finish_reason": getattr(choice, "finish_reason", "")},
        )

    def _mock(self, content: str) -> LLMReply:
        """离线模式：按原文哈希取录好的响应，供测试与断网演示。"""
        from app.services import fixtures

        payload = fixtures.load(content)
        if payload is None:
            raise AppError(
                ErrorCode.LLM_UNAVAILABLE,
                "离线模式没有找到这段原文的录制响应",
                detail="先跑 scripts/record_fixtures.py 录制，或把 LLM_PROVIDER 改回 openai",
            )
        # 夹具文件是 {meta, result} 两层：模型真正返回的是 result，不是整个信封
        data = payload.get("result") or {}
        return LLMReply(
            data=data,
            duration_ms=0,
            raw=json.dumps(data, ensure_ascii=False),
            attempts=1,
            meta={"model": "mock", "fixture": True},
        )
