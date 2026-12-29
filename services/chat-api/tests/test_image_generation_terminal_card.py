"""Terminal-card guarantees for streamed image generation (no pytest needed).

Run inside the chat-api container:
    python tests/test_image_generation_terminal_card.py
"""
import asyncio
import copy
import os
import sys
import unittest

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.enterprise_capabilities.image_design import engine


class Writer:
    def __init__(self):
        self.blocks = []

    async def __call__(self, block):
        self.blocks.append(copy.deepcopy(block))
        return True, ""


def _plan(**overrides):
    base = dict(
        category={"id": "social", "name": "社媒营销"},
        template={"id": "tpl-xiaohongshu", "name": "小红书笔记封面"},
        fields={"title": "测试标题"},
        ratio="3:4",
        resolution="1k",
        count=1,
        size="1152x1536",
        image_block_id="image_design_image_test",
        title="测试标题",
        noun="社媒营销海报",
        producer_name="image_design_generate",
        filename_prefix="design",
        prompt_for=lambda index: "prompt",
        tick_seconds=0.01,
    )
    base.update(overrides)
    return engine.DesignGenerationPlan(**base)


class TerminalCardTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_generation_writes_failed_card_on_the_same_block(self):
        writer = Writer()
        started = asyncio.Event()

        async def slow_image(**kwargs):
            started.set()
            await asyncio.sleep(30)
            return {}

        task = asyncio.create_task(engine.run_design_generation(
            _plan(), None, write_block=writer, image_fn=slow_image,
        ))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(writer.blocks[0]["state"], "running")
        self.assertEqual(writer.blocks[0]["id"], "image_design_image_test")
        last = writer.blocks[-1]
        self.assertEqual(last["id"], "image_design_image_test")
        self.assertEqual(last["state"], "failed")
        self.assertEqual(last["type"], "image")
        self.assertIn("中断", last["payload"]["error"])
        self.assertEqual(last["actions"][0]["key"], "retry")
        # The ticker must not write a stale running state after the terminal card.
        self.assertEqual(last, writer.blocks[-1])
        self.assertEqual([b["state"] for b in writer.blocks[-2:]], ["running", "failed"])

    async def test_unexpected_prompt_crash_writes_failed_card_instead_of_leaving_running(self):
        def boom(index):
            raise RuntimeError("prompt builder exploded")

        writer = Writer()
        result = await engine.run_design_generation(
            _plan(prompt_for=boom), None, write_block=writer, image_fn=None,
        )
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "image_generation_failed")
        self.assertEqual(result["blockId"], "image_design_image_test")
        last = writer.blocks[-1]
        self.assertEqual(last["id"], "image_design_image_test")
        self.assertEqual(last["state"], "failed")
        self.assertIn("prompt builder exploded", last["payload"]["error"])

    async def test_success_streams_running_then_done_on_one_block_id(self):
        writer = Writer()

        async def fake_image(**kwargs):
            return {
                "image_url": "https://signed.invalid/design-1.png",
                "object_path": "uploads/design-1.png",
                "bytes": b"png",
                "model_name": "fake-model",
            }

        class FakeHub:
            async def create_asset(self, **kwargs):
                return {"_id": "ast_1"}, {"version": 1}

        from unittest.mock import patch

        with patch.object(engine.asset_hub, "get_hub", lambda: FakeHub()):
            result = await engine.run_design_generation(
                _plan(), None, write_block=writer, image_fn=fake_image,
            )
        self.assertTrue(result["success"], result)
        ids = {block["id"] for block in writer.blocks}
        self.assertEqual(ids, {"image_design_image_test"})
        states = [block["state"] for block in writer.blocks]
        self.assertEqual(states[0], "running")
        self.assertEqual(states[-1], "done")
        self.assertEqual(writer.blocks[-1]["type"], "image")
        self.assertEqual(writer.blocks[-1]["payload"]["src"], "https://signed.invalid/design-1.png")


if __name__ == "__main__":
    unittest.main()
