"""Regression tests for the roadbook progress card and retired booking cards.

Run directly (no pytest needed):
    python tests/test_roadbook_progress.py
"""
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.enterprise_capabilities.roadbook import booking, progress, service
from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext


def _context() -> CapabilityExecutionContext:
    return CapabilityExecutionContext(
        tenant_id="tenant-a",
        user_id="user-a",
        conversation_id="conv-a",
        kernel_session_id="session-a",
        profile_version="profile-a",
        action_id="action-a",
        message_id="msg-a",
        turn_context={"language": "zh"},
    )


class RoadbookProgressDirectiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_emits_progress_task_block_as_extra_directive(self) -> None:
        ctx = _context()
        drawer = {
            "id": "drawer-1",
            "type": "config-drawer",
            "response": {
                "actionKey": "submit",
                "values": {"fields": {"destination": "云南", "days": 5}, "templateId": "rb-journal"},
            },
        }
        plan = {
            "id": "plan-1",
            "type": "itinerary-plan",
            "payload": {"plan": {"title": "云南 5 天", "days": [{"title": "第一天"}]}, "trip": {}},
            "response": {"actionKey": "confirm", "values": {}},
        }

        async def read_block(block_id, context):
            return {"drawer-1": drawer, "plan-1": plan}.get(block_id)

        write_progress = AsyncMock(return_value=True)
        with (
            patch.object(service, "_read_owned_block", side_effect=read_block),
            patch.object(
                service,
                "_normalize_plan",
                return_value={"days": 5, "route": [{"name": "昆明"}], "title": "云南 5 天"},
            ),
            patch.object(service.roadbook_templates, "render_roadbook", return_value="<html>ok</html>"),
            patch(
                "app.enterprise_capabilities.roadbook.geo.build_route_geo",
                new=AsyncMock(return_value={"status": "unavailable", "reason": "test"}),
            ),
            patch("app.enterprise_capabilities.roadbook.media.select_image_slots", return_value=[]),
            patch("app.enterprise_capabilities.roadbook.media.start_fill", return_value=None),
            patch("app.enterprise_capabilities.roadbook.progress.write_task_block", new=write_progress),
        ):
            result = await service.roadbook_generate(
                {"drawerBlockId": "drawer-1", "planBlockId": "plan-1"}, ctx
            )

        self.assertTrue(result.get("success"), result)
        expected_id = progress.task_block_id(message_id="msg-a", plan_block_id="plan-1")
        self.assertEqual(result["__movo_ui"]["type"], "artifact")
        self.assertEqual(
            result["__movo_ui_extra"],
            [{"v": 2, "type": "block", "blockId": expected_id}],
        )
        self.assertTrue(write_progress.await_count >= 1)
        first_block = write_progress.await_args_list[0].args[0]
        self.assertEqual(first_block["id"], expected_id)
        self.assertEqual(first_block["type"], "task")


class RoadbookBookingRetiredTests(unittest.IsolatedAsyncioTestCase):
    async def test_options_returns_disabled_without_rendering_a_card(self) -> None:
        ctx = _context()
        upsert = AsyncMock()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(booking.BOOKING_ENABLED_ENV, None)
            with patch.object(booking.block_hub, "upsert_block", new=upsert):
                result = await booking.roadbook_booking({"op": "options", "planBlockId": "plan-1"}, ctx)

        self.assertFalse(result.get("success"))
        self.assertEqual(result.get("code"), "booking_disabled")
        self.assertNotIn("__movo_ui", result)
        upsert.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
