"""Unit tests for pre-output provider stream retry (run with python -m unittest)."""
from __future__ import annotations

import asyncio
import unittest

from app.dsh_runtime.model_gateway.stream_guard import EmptyModelStreamError, nonempty_model_stream
from app.llm.types import LLMResponse, Message, Role


def chunk(text: str = '') -> LLMResponse:
    return LLMResponse(message=Message(role=Role.ASSISTANT, content=text))


class DropThenAnswer:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    async def astream(self, _messages, **_kwargs):
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError('aborted')
        yield chunk('answer after retry')


class PartialThenFail:
    def __init__(self) -> None:
        self.calls = 0

    async def astream(self, _messages, **_kwargs):
        self.calls += 1
        yield chunk('partial')
        raise RuntimeError('provider stream interrupted')


class EmptyThenAnswer:
    def __init__(self) -> None:
        self.calls = 0

    async def astream(self, _messages, **_kwargs):
        self.calls += 1
        if self.calls == 1:
            return
        yield chunk('answer')


async def collect(client):
    return [item async for item in nonempty_model_stream(client, [], {}, model='test')]


class StreamRetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_drop_before_output_retries_once_and_delivers(self):
        client = DropThenAnswer(1)
        items = await collect(client)
        self.assertEqual(client.calls, 2)
        self.assertEqual([item.content for item in items], ['answer after retry'])

    async def test_drop_before_output_twice_raises(self):
        client = DropThenAnswer(2)
        with self.assertRaises(RuntimeError):
            await collect(client)
        self.assertEqual(client.calls, 2)

    async def test_failure_after_partial_text_is_not_retried(self):
        client = PartialThenFail()
        seen = []
        with self.assertRaises(RuntimeError):
            async for item in nonempty_model_stream(client, [], {}, model='test'):
                seen.append(item.content)
        self.assertEqual(client.calls, 1)
        self.assertEqual(seen, ['partial'])

    async def test_empty_stream_still_retries(self):
        client = EmptyThenAnswer()
        items = await collect(client)
        self.assertEqual(client.calls, 2)
        self.assertEqual([item.content for item in items], ['answer'])


if __name__ == '__main__':
    unittest.main()
