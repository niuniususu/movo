"""Retry a provider stream once when it failed or ended before any useful output."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import logging
from typing import Any

from app.llm.stream_metrics import StreamMetrics
from app.llm.base import BaseLLMClient
from app.llm.types import LLMResponse, Message


LOG = logging.getLogger(__name__)


class EmptyModelStreamError(RuntimeError):
    pass


async def nonempty_model_stream(
    client: BaseLLMClient,
    messages: list[Message],
    kwargs: dict[str, Any],
    *,
    model: str,
    metrics: StreamMetrics | None = None,
) -> AsyncIterator[LLMResponse]:
    for attempt in range(2):
        if metrics is not None:
            metrics.fields["attempts"] = attempt + 1
        received_output = False
        try:
            async for chunk in client.astream(messages, **kwargs):
                if chunk.content or chunk.tool_calls:
                    received_output = True
                yield chunk
        except Exception as exc:  # provider stream dropped before any output
            if received_output or attempt == 1:
                raise
            LOG.warning(
                "Model stream failed before output; retrying once: %s",
                type(exc).__name__,
                extra={"model": model, "attempt": attempt + 1},
            )
            await asyncio.sleep(0.25)
            continue
        if received_output:
            return
        LOG.warning("Model stream contained no text or tool calls", extra={"model": model, "attempt": attempt + 1})
        if attempt == 0:
            await asyncio.sleep(0.25)
    raise EmptyModelStreamError("Model returned no text or tool calls after retry")
