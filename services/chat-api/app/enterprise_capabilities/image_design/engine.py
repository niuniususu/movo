"""Business-agnostic image-design generation runtime.

One engine owns progress streaming, retries, image asset registration and the
final image block. Poster and generic image_design both pass a prompt builder
and labels; neither duplicates the generation loop.
"""
from __future__ import annotations

import asyncio
import logging
import mimetypes
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from app.assets import hub as asset_hub

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)
TICK_SECONDS = 1.5
RATIO_LABELS = {"3:4": "竖版 3:4", "1:1": "方图 1:1", "4:3": "横版 4:3"}
RESOLUTION_LABELS = {"1k": "标准 1K", "2k": "高清 2K"}


@dataclass
class DesignGenerationPlan:
    category: dict[str, Any]
    template: dict[str, Any]
    fields: dict[str, Any]
    ratio: str
    resolution: str
    count: int
    size: str
    image_block_id: str
    title: str
    noun: str
    producer_name: str
    filename_prefix: str
    prompt_for: Callable[[int], str]
    style_hint: str = ""
    template_note: str = ""
    sources: list[dict[str, Any]] = field(default_factory=list)
    tick_seconds: float = TICK_SECONDS


def design_image_block(
    *,
    block_id: str,
    title: str,
    subtitle: str,
    alt: str,
    caption: str,
    state: str,
    category: dict[str, Any],
    template: dict[str, Any] | None,
    percent: int,
    stage: str,
    elapsed: int,
    src: str = "",
    extra: dict[str, Any] | None = None,
    actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "src": src,
        "alt": alt,
        "caption": caption,
        "categoryId": str(category.get("id") or ""),
        "categoryName": str(category.get("name") or ""),
        "templateId": template.get("id") if template else "",
        "templateName": template.get("name") if template else "",
        "generation": {"percent": max(0, min(100, int(percent))), "stage": stage, "elapsedSeconds": max(0, int(elapsed))},
    }
    if extra:
        payload.update(extra)
    block: dict[str, Any] = {
        "id": block_id,
        "type": "image",
        "state": state,
        "meta": {"title": title, "subtitle": subtitle, "tone": "info"},
        "payload": payload,
    }
    if actions:
        block["actions"] = actions
    return block


async def run_design_generation(
    plan: DesignGenerationPlan,
    context: "CapabilityExecutionContext",
    *,
    write_block: Callable[[dict[str, Any]], Awaitable[tuple[bool, str]]],
    image_fn: Callable[..., Awaitable[dict[str, Any]]],
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Generate count images from a confirmed plan and stream one image block."""
    category = plan.category
    template = plan.template
    ratio = plan.ratio
    resolution = plan.resolution
    count = max(1, min(4, int(plan.count or 1)))
    size = plan.size
    noun = plan.noun
    title = plan.title
    style_hint = plan.style_hint
    image_block_id = plan.image_block_id
    resolution_label = RESOLUTION_LABELS.get(resolution, resolution)
    ratio_label = RATIO_LABELS.get(ratio, ratio)
    alt = f"{title} {noun}".strip()
    started = monotonic()
    state: dict[str, Any] = {"percent": 6, "index": 1, "stage": f"准备{noun}文案与版式", "elapsed": 0}
    stop = asyncio.Event()

    block_title = f"{noun}生成 · {template['name']}"
    block_subtitle = "正在调用图像模型绘制，进度将实时刷新"

    def running_block(extra: dict[str, Any] | None = None) -> dict[str, Any]:
        return design_image_block(
            block_id=image_block_id,
            title=block_title,
            subtitle=block_subtitle,
            alt=alt,
            caption="",
            state="running",
            category=category,
            template=template,
            percent=state["percent"],
            stage=state["stage"],
            elapsed=state["elapsed"],
            extra={"ratio": ratio, "resolution": resolution_label, "size": size, "count": count, **(extra or {})},
        )

    images: list[dict[str, Any]] = []
    registered_assets: list[dict[str, Any]] = []
    asset_failures: list[str] = []
    failures: list[str] = []

    ok, err = await write_block(running_block({"images": []}))
    if not ok:
        return {"success": False, "ok": False, "code": "block_write_failed", "message": f"无法渲染生图卡片：{err}"[:500]}

    async def _mark_failed(message: str, *, stage: str = "生成失败") -> None:
        """Persist a terminal failed card so the UI never keeps a stuck progress bar."""
        elapsed_now = int(monotonic() - started)
        try:
            await write_block(design_image_block(
                block_id=image_block_id,
                title=f"{noun}生成失败 · {template['name']}",
                subtitle="生图服务未完成本次请求，可稍后重试",
                alt=alt,
                caption="",
                state="failed",
                category=category,
                template=template,
                percent=100,
                stage=stage,
                elapsed=elapsed_now,
                extra={
                    "error": str(message)[:400], "ratio": ratio, "resolution": resolution_label,
                    "size": size, "count": count, "images": list(images),
                },
                actions=[{
                    "key": "retry", "label": "重试生成", "kind": "send_prompt", "style": "primary",
                    "prompt": f"请用相同配置和模板「{template['name']}」重新生成{noun}。",
                }],
            ))
        except Exception:  # noqa: BLE001 - failure reporting must never mask the original error
            logger.warning("image design: failed to persist terminal failed card block=%s", image_block_id)

    async def ticker() -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=float(plan.tick_seconds or TICK_SECONDS))
                break
            except asyncio.TimeoutError:
                pass
            if stop.is_set():
                break
            elapsed = int(monotonic() - started)
            state["percent"] = min(92, state["percent"] + 6)
            state["elapsed"] = elapsed
            prefix = f"第 {state['index']}/{count} 张 · " if count > 1 else ""
            if not str(state["stage"]).startswith("图像服务暂时异常"):
                state["stage"] = prefix + f"图像模型生成中（已用时 {elapsed}s）"
            await write_block(running_block({"images": images}))

    tick = asyncio.create_task(ticker())

    async def _stop_ticker() -> None:
        stop.set()
        try:
            await asyncio.wait_for(asyncio.shield(tick), timeout=3.0)
        except BaseException:  # noqa: BLE001 - cancellation or a slow write: drop the ticker
            tick.cancel()
            try:
                await tick
            except BaseException:  # noqa: BLE001
                pass

    try:
        for index in range(1, count + 1):
            state["index"] = index
            prompt = plan.prompt_for(index)
            generated: dict[str, Any] = {}
            last_error: Exception | None = None
            for attempt in range(1, 4):
                try:
                    state["stage"] = (
                        f"第 {index}/{count} 张 · 图像模型生成中（已用时 {int(monotonic() - started)}s）"
                        if count > 1
                        else f"图像模型生成中（已用时 {int(monotonic() - started)}s）"
                    )
                    generated = await image_fn(prompt=prompt, context=context, size=size)
                    image_url = str(generated.get("image_url") or "").strip()
                    object_path = str(generated.get("object_path") or "").strip()
                    if not image_url or not object_path:
                        raise RuntimeError(str(generated.get("error") or "生图服务未返回可用图片"))
                    break
                except Exception as exc:  # noqa: BLE001 - retried below, then surfaced on the card
                    last_error = exc
                    generated = {}
                    logger.warning("image design %s attempt %s/3 failed: %s", index, attempt, str(exc)[:240])
                    if attempt >= 3:
                        break
                    state["stage"] = f"图像服务暂时异常，正在重试（{attempt + 1}/3）"
                    await write_block(running_block({"images": images}))
                    await sleep(2.0)
            if generated:
                model_name = str(generated.get("model_name") or "").strip()[:80]
                images.append({
                    "src": image_url,
                    "alt": f"{alt} · 第 {index} 张" if count > 1 else alt,
                    "objectPath": object_path,
                    "model": model_name,
                    "index": index,
                })
                try:
                    image_bytes = generated.get("bytes")
                    if not isinstance(image_bytes, (bytes, bytearray)):
                        image_bytes = None
                    image_mime = (mimetypes.guess_type(object_path)[0] if object_path else "") or "image/png"
                    image_title = f"{title} · {template['name']}" + (f" · 第 {index} 张" if count > 1 else "")
                    image_asset, image_version = await asset_hub.get_hub().create_asset(
                        main_id=str(getattr(context, "tenant_id", "") or ""),
                        user_id=str(getattr(context, "user_id", "") or ""),
                        session_id=str(getattr(context, "conversation_id", "") or ""),
                        agent_key=plan.producer_name,
                        role="deliverable",
                        kind="image",
                        title=image_title,
                        content=image_bytes,
                        object_key=object_path,
                        mime=image_mime,
                        filename=f"{plan.filename_prefix}-{index}{mimetypes.guess_extension(image_mime) or '.png'}",
                        author="agent",
                        summary=f"{template['name']} · {ratio_label} · {resolution_label}",
                        producer={
                            "type": "tool",
                            "name": plan.producer_name,
                            "version": str(getattr(context, "profile_version", "") or ""),
                            "categoryId": str(category.get("id") or ""),
                            "templateId": str(template.get("id") or ""),
                            "ratio": ratio,
                            "resolution": resolution,
                            "count": count,
                            "index": index,
                        },
                        message_id=str(getattr(context, "message_id", "") or "") or None,
                        tool_call_id=str(getattr(context, "action_id", "") or "") or None,
                        block_id=image_block_id,
                    )
                    ref = {"assetId": image_asset["_id"], "version": int(image_version["version"]), "index": index}
                    images[-1]["assetId"] = ref["assetId"]
                    images[-1]["assetVersion"] = ref["version"]
                    registered_assets.append(ref)
                except Exception as exc:  # image succeeded; report the ledger gap honestly
                    asset_failures.append(f"第 {index} 张：{type(exc).__name__}: {str(exc)[:160]}")
                    logger.warning("image design asset registration failed index=%s: %s", index, str(exc)[:240])
                state["percent"] = max(state["percent"], min(92, int(10 + 82 * index / count)))
                state["stage"] = f"已完成 {len(images)}/{count} 张" if count > 1 else "质检与整理输出"
                await write_block(running_block({"images": images, "assets": registered_assets}))
            else:
                failures.append(str(f"{type(last_error).__name__}: {last_error}")[:300] if last_error else "image generation failed")
    except asyncio.CancelledError:
        # The caller went away mid-generation (gateway timeout / client
        # disconnect). Stop the ticker first, then leave a terminal card so the
        # same image component shows "failed" instead of a progress bar stuck at
        # its last percentage forever.
        await _stop_ticker()
        try:
            await asyncio.shield(asyncio.wait_for(
                _mark_failed("生成被中断（请求超时或连接断开），请重试", stage="生成被中断"),
                timeout=5.0,
            ))
        except BaseException:  # noqa: BLE001 - cancellation must still propagate
            pass
        raise
    except Exception as exc:  # noqa: BLE001 - an unexpected crash must not leave a running card
        await _stop_ticker()
        logger.exception("image design generation failed unexpectedly: %s", str(exc)[:240])
        await _mark_failed(f"生成异常：{type(exc).__name__}: {str(exc)[:200]}")
        return {
            "success": False, "ok": False, "code": "image_generation_failed",
            "blockId": image_block_id, "message": str(exc)[:400],
            "__movo_ui": {"v": 2, "type": "block", "blockId": image_block_id},
            "next": "生图失败已在卡片上提示并可重试；用一两句话如实告知用户失败原因，不要编造图片。",
        }
    finally:
        await _stop_ticker()
    elapsed = int(monotonic() - started)
    if not images:
        message = str(failures[-1] if failures else "image generation failed")[:400]
        await _mark_failed(message)
        logger.warning("image design generation failed: %s", message)
        return {
            "success": False, "ok": False, "code": "image_generation_failed",
            "blockId": image_block_id, "message": message,
            "__movo_ui": {"v": 2, "type": "block", "blockId": image_block_id},
            "next": "生图失败已在卡片上提示并可重试；用一两句话如实告知用户失败原因，不要编造图片。",
        }
    model_name = str(images[0].get("model") or "").strip()[:80]
    primary = images[0]
    caption = " · ".join(part for part in [
        title, template["name"], model_name, f"{ratio_label} · {resolution_label}", f"{len(images)} 张",
    ] if part)
    block_subtitle = "已完成，可查看原图或换一张" if not failures else f"已完成 {len(images)}/{count} 张，部分生成失败"
    actions = [{
        "key": "regenerate", "label": "换一张", "kind": "send_prompt", "style": "primary",
        "prompt": f"请用相同配置和模板「{template['name']}」重新生成一张{noun}。",
    }]
    extra: dict[str, Any] = {
        "images": images,
        "model": model_name,
        "objectPath": primary.get("objectPath", ""),
        "ratio": ratio,
        "resolution": resolution_label,
        "size": size,
        "count": count,
        "assets": registered_assets,
    }
    if failures:
        extra["failures"] = failures
    if asset_failures:
        extra["assetRegistrationFailures"] = asset_failures[:6]
    written, werr = await write_block(design_image_block(
        block_id=image_block_id,
        title=f"{noun}生成结果 · {template['name']}",
        subtitle=block_subtitle,
        alt=alt,
        caption=caption,
        state="done",
        category=category,
        template=template,
        percent=100,
        stage="已完成",
        elapsed=elapsed,
        src=str(primary["src"]),
        extra=extra,
        actions=actions,
    ))
    if not written:
        return {
            "success": False, "ok": False, "code": "block_write_failed", "blockId": image_block_id,
            "imageUrl": primary["src"], "message": f"{noun}已生成但结果卡片更新失败：{werr}"[:500],
            "__movo_ui": {"v": 2, "type": "block", "blockId": image_block_id},
        }
    return {
        "success": True, "ok": True, "blockId": image_block_id, "imageUrl": primary["src"],
        "__movo_ui": {"v": 2, "type": "block", "blockId": image_block_id},
        "images": [item["src"] for item in images], "generatedCount": len(images), "failedCount": len(failures),
        "objectPath": primary.get("objectPath", ""), "categoryId": str(category.get("id") or ""),
        "categoryName": str(category.get("name") or ""), "templateId": template["id"],
        "templateName": template["name"], "model": model_name, "ratio": ratio_label,
        "resolution": resolution_label, "size": size, "count": count,
        "assets": registered_assets, "assetRegistrationFailures": asset_failures,
        "elapsedSeconds": elapsed, "templateNote": plan.template_note,
        "next": (
            f"{noun}已生成并显示在 image 卡片中（含查看原图与换一张）。用一两句话告诉用户已生成及所用模板、比例/分辨率/张数，"
            "不要复述提示词或贴出长 URL。" + (" 部分图片生成失败，请如实告知成功/失败张数。" if failures else "")
        ),
    }
