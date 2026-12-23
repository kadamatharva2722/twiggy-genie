from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from groq import APIError, APIStatusError, AsyncGroq, RateLimitError

from app.config import get_settings
from app.errors import AppError, ErrorCode

logger = logging.getLogger(__name__)


@dataclass
class LLMToolCall:
    id: str
    name: str
    arguments_raw: str


@dataclass
class LLMResponse:
    content: str
    tool_calls: list[LLMToolCall] = field(default_factory=list)
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    fallback_used: bool = False


class LLMClient(Protocol):
    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse: ...


def _parse_retry_after(exc: APIStatusError, default_s: float = 1.0) -> float:
    try:
        header = exc.response.headers.get("retry-after")
        if header:
            val = float(header)
            if 0 < val <= 3.0:
                return val
            if val > 3.0:
                return 3.0
    except Exception:
        pass
    return default_s


class GroqLLMClient:
    """AsyncGroq wrapper with 429 retry + fallback across env-configured models."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        primary_model: str | None = None,
        fallback_models: list[str] | None = None,
        max_retries_per_model: int = 1,
    ) -> None:
        settings = get_settings()
        self._api_key = settings.GROQ_API_KEY if api_key is None else api_key
        primary = settings.GROQ_PRIMARY_MODEL if primary_model is None else primary_model
        fallbacks = (
            settings.groq_fallback_models_list if fallback_models is None else fallback_models
        )
        self._models = [m for m in [primary, *fallbacks] if m]
        self._max_retries = max_retries_per_model
        self._client: AsyncGroq | None = None

    def _get_client(self) -> AsyncGroq:
        if not self._api_key:
            raise AppError(
                ErrorCode.INTERNAL_ERROR,
                "Groq API key is not configured.",
                status_code=503,
            )
        if not self._models:
            raise AppError(
                ErrorCode.INTERNAL_ERROR,
                "No Groq model is configured in environment variables.",
                status_code=503,
            )
        if self._client is None:
            self._client = AsyncGroq(api_key=self._api_key, max_retries=0)
        return self._client

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        client = self._get_client()
        last_429 = False

        for idx, model in enumerate(self._models):
            for attempt in range(self._max_retries + 1):
                try:
                    resp = await client.chat.completions.create(
                        model=model,
                        messages=messages,
                        tools=tools,
                        tool_choice="auto",
                        temperature=0.0,
                        max_tokens=512,
                    )
                    choice = resp.choices[0].message
                    calls: list[LLMToolCall] = []
                    for tc in (choice.tool_calls or []):
                        calls.append(
                            LLMToolCall(
                                id=tc.id,
                                name=tc.function.name,
                                arguments_raw=tc.function.arguments or "{}",
                            )
                        )
                    usage = getattr(resp, "usage", None)
                    return LLMResponse(
                        content=(choice.content or "").strip(),
                        tool_calls=calls,
                        model=model,
                        prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                        completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                        fallback_used=(idx > 0),
                    )
                except (RateLimitError, APIStatusError) as exc:
                    status = getattr(exc, "status_code", None)
                    if status == 429 or isinstance(exc, RateLimitError):
                        last_429 = True
                        logger.warning("Groq 429 on model=%s attempt=%d", model, attempt + 1)
                        if attempt < self._max_retries:
                            wait_s = _parse_retry_after(exc, default_s=1.0)
                            await asyncio.sleep(wait_s)
                            continue
                        break  # Move to next fallback model
                    logger.error("Groq API error on model=%s status=%s", model, status)
                    raise AppError(
                        ErrorCode.INTERNAL_ERROR,
                        "The assistant is temporarily unavailable. Please try again.",
                        status_code=502,
                    )
                except APIError as exc:
                    logger.error("Groq connection/API error on model=%s type=%s", model, type(exc).__name__)
                    raise AppError(
                        ErrorCode.INTERNAL_ERROR,
                        "The assistant is temporarily unavailable. Please try again.",
                        status_code=502,
                    )

        if last_429:
            raise AppError(
                ErrorCode.RATE_LIMITED,
                "Genie hit the Groq free-plan rate limit right now. Your cart is safe — please retry in a moment.",
                status_code=429,
            )
        raise AppError(
            ErrorCode.INTERNAL_ERROR,
            "The assistant is temporarily unavailable. Please try again.",
            status_code=502,
        )
