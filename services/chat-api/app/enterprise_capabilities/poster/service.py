"""poster_generate: turn a user-confirmed config drawer into real poster images.

Flow (rendered with standard MOVO blocks):
  task (parse progress) -> config-drawer (templates + previews + ratio/resolution/count + dynamic form)
  -> poster_generate -> image (streamed progress, multi-image).

The tool reads the submitted config-drawer response ({templateId, options:{ratio,resolution,count}, fields:{...}}),
builds the poster prompt, and updates a standard image block in place while generating.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import TYPE_CHECKING, Any

from app.enterprise_capabilities.blocks.service import ui_block
from app.movo_ui import blocks as block_hub

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)

MAX_PROMPT_CHARS = 7000
DEFAULT_DRAWER_BLOCK_ID = "poster_config_drawer"
DEFAULT_FORM_BLOCK_ID = "poster_config_form"
DEFAULT_CHOICE_BLOCK_ID = "poster_template_choice"
DEFAULT_IMAGE_BLOCK_ID = "poster_image_card"
TICK_SECONDS = 1.5

# (ratio, resolution) -> real image-model size. Verified accepted by gpt-image-2 on the configured gateway.
RATIO_SIZES: dict[str, dict[str, str]] = {
    "3:4": {"1k": "1152x1536", "2k": "1536x2048"},
    "1:1": {"1k": "1024x1024", "2k": "2048x2048"},
    "4:3": {"1k": "1536x1152", "2k": "2048x1536"},
}
RATIO_LABELS = {"3:4": "竖版 3:4", "1:1": "方图 1:1", "4:3": "横版 4:3"}
RESOLUTION_LABELS = {"1k": "标准 1K", "2k": "高清 2K"}

POSTER_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "tpl-aurora",
        "name": "星云极光",
        "mood": "科技 · 现代 · 夜间出发",
        "description": "深蓝到紫罗兰的渐变夜空、极光光晕与细星点，大字标题醒目，适合高端线路与新品发布。",
        "palette": "deep navy to violet gradient with aurora glow, subtle stars, luminous typography",
        "recommended": True,
        "previewUrl": "/poster-templates/tpl-aurora.svg",
    },
    {
        "id": "tpl-editorial",
        "name": "白纸编辑",
        "mood": "极简 · 杂志 · 文艺慢游",
        "description": "米白纸感、克制的衬线大标题与充足留白，像旅行杂志封面，适合深度慢游与人文线路。",
        "palette": "warm off-white paper, editorial serif headline, generous whitespace, muted sage accent",
        "recommended": False,
        "previewUrl": "/poster-templates/tpl-editorial.svg",
    },
    {
        "id": "tpl-festival",
        "name": "暖阳市集",
        "mood": "活泼 · 节庆 · 亲子",
        "description": "橙黄暖色、圆形几何装饰与手写感动感笔触，适合亲子、节庆与限时优惠活动。",
        "palette": "warm orange and sunny yellow, rounded geometric shapes, playful hand-lettered accents",
        "recommended": False,
        "previewUrl": "/poster-templates/tpl-festival.svg",
    },
]


def _template_lookup() -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for item in POSTER_TEMPLATES:
        table[str(item["id"]).lower()] = item
        table[str(item["name"]).lower()] = item
    return table


def _text(value: Any, limit: int = 400) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return " ".join(str(value).split()).strip()[:limit]


def _highlights(value: Any) -> list[str]:
    raw: list[Any]
    if isinstance(value, list):
        raw = value
    elif isinstance(value, str):
        raw = [line.strip(" -•·*\t") for line in value.splitlines()]
    else:
        raw = []
    out: list[str] = []
    for item in raw:
        text = _text(item, 120)
        if text and text not in out:
            out.append(text)
        if len(out) >= 6:
            break
    return out


def _looks_like_form_values(values: Any) -> dict[str, Any]:
    if not isinstance(values, dict):
        return {}
    inner = values.get("values")
    if isinstance(inner, dict):
        return inner
    return values


async def _read_owned_block(block_id: str, context: "CapabilityExecutionContext") -> dict[str, Any] | None:
    doc = await block_hub.get_block(block_id)
    if not isinstance(doc, dict):
        return None
    if str(doc.get("main_id") or "") != str(context.tenant_id or ""):
        return None
    if str(doc.get("user_id") or "") != str(context.user_id or ""):
        return None
    conversation = str(context.conversation_id or "")
    if conversation and str(doc.get("conversationId") or "") != conversation:
        return None
    return doc


async def _latest_block_of_type(context: "CapabilityExecutionContext", types: tuple[str, ...]) -> dict[str, Any] | None:
    """Fallback discovery: the newest block of the given type(s) in this conversation."""
    try:
        blocks = await block_hub.list_blocks(
            context.conversation_id,
            main_id=context.tenant_id,
            user_id=context.user_id,
            limit=200,
        )
    except Exception:  # noqa: BLE001 - discovery is best effort
        return None
    candidates = [item for item in blocks if isinstance(item, dict) and str(item.get("type") or "") in types]
    if not candidates:
        return None
    submitted = [item for item in candidates if isinstance(item.get("response"), dict)]
    pool = submitted or candidates
    return pool[-1]


def _response_values(doc: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(doc, dict):
        return {}
    response = doc.get("response")
    if not isinstance(response, dict):
        return {}
    return _looks_like_form_values(response.get("values"))


def _normalize_options(raw: Any) -> tuple[str, str, int, str]:
    options = raw if isinstance(raw, dict) else {}
    ratio = _text(options.get("ratio"), 16).lower()
    if ratio not in RATIO_SIZES:
        ratio = "3:4"
    resolution = _text(options.get("resolution"), 16).lower()
    if resolution not in RESOLUTION_LABELS:
        resolution = "1k"
    count_raw = options.get("count", 1)
    try:
        count = int(float(str(count_raw).strip() or "1"))
    except (TypeError, ValueError):
        count = 1
    count = max(1, min(4, count))
    return ratio, resolution, count, RATIO_SIZES[ratio][resolution]


def build_poster_prompt(
    fields: dict[str, Any],
    template: dict[str, Any],
    style_hint: str = "",
    *,
    ratio: str = "3:4",
    resolution: str = "1k",
    size: str = "1152x1536",
    count: int = 1,
    index: int = 1,
) -> str:
    title = _text(fields.get("title"), 80) or "精选旅行线路"
    subtitle = _text(fields.get("subtitle"), 100)
    destination = _text(fields.get("destination"), 80)
    date = _text(fields.get("date"), 80)
    days = _text(fields.get("days"), 20)
    price = _text(fields.get("price"), 60)
    highlights = _highlights(fields.get("highlights"))
    audience = _text(fields.get("audience"), 60)
    width, _, height = str(size).partition("x")
    resolution_label = RESOLUTION_LABELS.get(resolution, resolution)
    lines: list[str] = [
        "请担任资深旅行社视觉设计师，生成一张可以直接用于宣传的旅行海报（"
        + RATIO_LABELS.get(ratio, ratio)
        + "，" + str(width) + "x" + str(height) + " 像素，" + resolution_label + "）。",
        "",
        "【核心文案——必须逐字准确出现在画面中，使用规范简体中文】",
        "主标题：" + title,
    ]
    for label, value in (("副标题", subtitle), ("目的地", destination), ("出行日期", date),
                         ("行程天数", f"{days} 天" if days and not days.endswith("天") else days),
                         ("参考价格", price), ("适合人群", audience)):
        if value:
            lines.append(label + "：" + value)
    if highlights:
        lines.append("行程亮点（逐条列出，用圆点或序号）：")
        lines.extend("· " + item for item in highlights)
    lines += [
        "",
        "【视觉风格】模板「" + str(template.get("name")) + "」（" + str(template.get("mood")) + "）：" + str(template.get("description")),
        "视觉方向：" + str(template.get("palette")) + "。",
    ]
    hint = _text(style_hint, 500)
    if hint:
        lines.append("补充风格要求：" + hint)
    if count > 1:
        lines.append(f"本张是同一组海报中的第 {max(1, min(count, index))}/{count} 张：核心文案、模板与主色保持一致；在构图、主视觉配图或装饰细节上略有变化。")
    lines += [
        "",
        "【构图与质量要求】",
        "- 主标题最大、最醒目；次要信息层级清晰，所有文字与背景有足够对比度，绝不压字、重叠、截断或乱码。",
        "- 用与目的地气质相符的真实摄影感风景或精致插画作为主视觉，留出干净的文案区，整体像专业旅行社成品海报。",
        "- 不要出现任何未提供的价格、日期、电话、联系人、二维码或虚假 logo；不要水印；不要英文乱码。",
        "- 仅输出一张完整海报画面，不要边框样机、不要多张拼图。",
    ]
    return "\n".join(lines)[:MAX_PROMPT_CHARS]


def _image_block(*, block_id: str, title: str, subtitle: str, alt: str, caption: str, state: str,
                 template: dict[str, Any] | None, percent: int, stage: str, elapsed: int,
                 src: str = "", extra: dict[str, Any] | None = None,
                 actions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "src": src,
        "alt": alt,
        "caption": caption,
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


async def _write_block(block: dict[str, Any], context: "CapabilityExecutionContext") -> tuple[bool, str]:
    result = await ui_block({"block": block}, context)
    if not isinstance(result, dict) or not result.get("success"):
        message = str((result or {}).get("message") or "block write failed")
        logger.warning("poster block write failed id=%s: %s", block.get("id"), message[:200])
        return False, message
    return True, ""


async def poster_generate(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    """Generate posters from the user-confirmed config drawer (template, options and parsed fields)."""
    args = arguments if isinstance(arguments, dict) else {}
    drawer_explicit = _text(args.get("drawerBlockId"), 64)
    image_block_id = _text(args.get("imageBlockId"), 64)
    if not image_block_id:
        existing_image = await _latest_block_of_type(context, ("image",))
        image_block_id = str((existing_image or {}).get("id") or "") or DEFAULT_IMAGE_BLOCK_ID
    if not block_hub.BLOCK_ID_RE.match(image_block_id):
        return {"success": False, "ok": False, "code": "invalid_block_id", "message": "imageBlockId is invalid"}

    drawer_doc: dict[str, Any] | None = None
    if drawer_explicit:
        drawer_doc = await _read_owned_block(drawer_explicit, context)
        if drawer_doc is None:
            return {"success": False, "ok": False, "code": "config_drawer_not_found",
                    "message": f"未找到配置抽屉块 {drawer_explicit}，请让用户通过右上角入口打开配置抽屉并提交。"}
    else:
        drawer_doc = await _latest_block_of_type(context, ("config-drawer",))

    fields: dict[str, Any] = {}
    options_raw: dict[str, Any] = {}
    drawer_template = ""
    template_note = ""

    if drawer_doc is not None:
        responses = drawer_doc.get("response")
        if not isinstance(responses, dict):
            return {
                "success": False, "ok": False, "code": "config_drawer_not_submitted",
                "blockId": str(drawer_doc.get("id") or ""),
                "message": "用户尚未在配置抽屉中点击生成，不能生成海报。",
                "next": "请让用户点击页面右上角的配置入口，在抽屉里选好模板/规格并确认生成；收到含 [块提交] 的消息后再调用 poster_generate。",
            }
        values = responses.get("values") if isinstance(responses.get("values"), dict) else {}
        if isinstance(values.get("fields"), dict):
            fields = dict(values["fields"])
        elif isinstance(values.get("values"), dict):
            fields = dict(values["values"])
        options_raw = values.get("options") if isinstance(values.get("options"), dict) else {}
        drawer_template = _text(values.get("templateId"), 60)
    else:
        # Legacy fallback: inline form block + choice block from the first poster flow.
        form_block_id = _text(args.get("formBlockId"), 64) or DEFAULT_FORM_BLOCK_ID
        choice_block_id = _text(args.get("choiceBlockId"), 64) or DEFAULT_CHOICE_BLOCK_ID
        form_doc = await _read_owned_block(form_block_id, context)
        if form_doc is None and not _text(args.get("formBlockId"), 64):
            form_doc = await _latest_block_of_type(context, ("form",))
        if form_doc is None:
            return {"success": False, "ok": False, "code": "config_form_not_found",
                    "message": "未找到海报配置（config-drawer 或 form），请先生成配置并让用户确认。",
                    "next": "先调用 ui_block 渲染 config-drawer 配置抽屉，让用户确认后再生成。"}
        fields = _response_values(form_doc)
        choice_doc = await _read_owned_block(choice_block_id, context)
        if choice_doc is None and not _text(args.get("choiceBlockId"), 64):
            choice_doc = await _latest_block_of_type(context, ("choice",))
        choice_values = _response_values(choice_doc)
        selected = choice_values.get("selected")
        if isinstance(selected, list):
            selected = selected[0] if selected else ""
        if not drawer_template and isinstance(selected, str):
            drawer_template = _text(selected, 60)

    explicit_fields = args.get("fields")
    if isinstance(explicit_fields, dict) and explicit_fields:
        fields = {**fields, **explicit_fields}
    if not fields:
        return {
            "success": False, "ok": False, "code": "config_form_not_submitted",
            "message": "用户尚未提交海报配置，不能生成海报。",
            "next": "请让用户在右上角配置抽屉里核对行程信息并点击生成；收到 [块提交] 后再调用 poster_generate。",
        }

    for key in ("ratio", "resolution", "count"):
        if args.get(key) is not None:
            options_raw = {**options_raw, key: args.get(key)}
    ratio, resolution, count, size = _normalize_options(options_raw)
    resolution_label = RESOLUTION_LABELS[resolution]
    ratio_label = RATIO_LABELS[ratio]

    template_raw = _text(args.get("templateId"), 60) or drawer_template
    lookup = _template_lookup()
    template = lookup.get(template_raw.lower()) if template_raw else None
    if template is None and template_raw:
        for item in POSTER_TEMPLATES:
            if template_raw.lower() in str(item["name"]).lower() or str(item["name"]) in template_raw:
                template = item
                break
    if template is None:
        template = next((item for item in POSTER_TEMPLATES if item.get("recommended")), POSTER_TEMPLATES[0])
        if template_raw:
            template_note = f"未识别的模板 {template_raw}，已回退到推荐模板"
        else:
            template_note = "未指定模板，使用推荐模板"

    title = _text(fields.get("title"), 80) or "精选旅行线路"
    alt = (title + " 海报").strip()
    style_hint = _text(args.get("styleHint"), 500)
    started = time.monotonic()
    state: dict[str, Any] = {"percent": 6, "index": 1, "stage": "准备海报文案与版式", "elapsed": 0}
    stop = asyncio.Event()

    block_title = f"海报生成 · {template['name']}"
    block_subtitle = "正在调用图像模型绘制，进度将实时刷新"

    def running_block(extra: dict[str, Any] | None = None) -> dict[str, Any]:
        return _image_block(
            block_id=image_block_id,
            title=block_title,
            subtitle=block_subtitle,
            alt=alt, caption="", state="running", template=template,
            percent=state["percent"], stage=state["stage"], elapsed=state["elapsed"],
            extra={"ratio": ratio, "resolution": resolution_label, "size": size, "count": count, **(extra or {})},
        )

    images: list[dict[str, Any]] = []
    failures: list[str] = []

    ok, err = await _write_block(running_block({"images": []}), context)
    if not ok:
        return {"success": False, "ok": False, "code": "block_write_failed", "message": f"无法渲染生图卡片：{err}"[:500]}

    async def ticker() -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=TICK_SECONDS)
                break
            except asyncio.TimeoutError:
                pass
            if stop.is_set():
                break
            elapsed = int(time.monotonic() - started)
            state["percent"] = min(92, state["percent"] + 6)
            state["elapsed"] = elapsed
            prefix = f"第 {state['index']}/{count} 张 · " if count > 1 else ""
            if not str(state["stage"]).startswith("图像服务暂时异常"):
                state["stage"] = prefix + f"图像模型生成中（已用时 {elapsed}s）"
            await _write_block(running_block({"images": images}), context)

    tick = asyncio.create_task(ticker())
    try:
        for index in range(1, count + 1):
            state["index"] = index
            prompt = build_poster_prompt(
                fields, template, style_hint,
                ratio=ratio, resolution=resolution, size=size, count=count, index=index,
            )
            generated: dict[str, Any] = {}
            last_error: Exception | None = None
            for attempt in range(1, 4):
                try:
                    state["stage"] = (f"第 {index}/{count} 张 · 图像模型生成中（已用时 {int(time.monotonic() - started)}s）" if count > 1 else f"图像模型生成中（已用时 {int(time.monotonic() - started)}s）")
                    generated = await generate_poster_image(prompt=prompt, context=context, size=size)
                    image_url = str(generated.get("image_url") or "").strip()
                    object_path = str(generated.get("object_path") or "").strip()
                    if not image_url or not object_path:
                        raise RuntimeError(str(generated.get("error") or "生图服务未返回可用图片"))
                    break
                except Exception as exc:  # noqa: BLE001 - retried below, then surfaced on the card
                    last_error = exc
                    generated = {}
                    logger.warning("poster_generate image %s attempt %s/3 failed: %s", index, attempt, str(exc)[:240])
                    if attempt >= 3:
                        break
                    state["stage"] = f"图像服务暂时异常，正在重试（{attempt + 1}/3）"
                    await _write_block(running_block({"images": images}), context)
                    await asyncio.sleep(2.0)
            if generated:
                model_name = _text(generated.get("model_name"), 80)
                images.append({
                    "src": image_url,
                    "alt": f"{alt} · 第 {index} 张" if count > 1 else alt,
                    "objectPath": object_path,
                    "model": model_name,
                    "index": index,
                })
                state["percent"] = max(state["percent"], min(92, int(10 + 82 * index / count)))
                state["stage"] = f"已完成 {len(images)}/{count} 张" if count > 1 else "质检与整理输出"
                await _write_block(running_block({"images": images}), context)
            else:
                failures.append(_text(f"{type(last_error).__name__}: {last_error}", 300) if last_error else "image generation failed")
    finally:
        stop.set()
        try:
            await tick
        except Exception:  # pragma: no cover - defensive
            pass

    elapsed = int(time.monotonic() - started)
    if not images:
        message = _text(failures[-1] if failures else "image generation failed", 400)
        await _write_block(_image_block(
            block_id=image_block_id, title=f"海报生成失败 · {template['name']}",
            subtitle="生图服务未完成本次请求，可稍后重试", alt=alt, caption="", state="failed", template=template,
            percent=100, stage="生成失败", elapsed=elapsed,
            extra={"error": message, "ratio": ratio, "resolution": resolution_label, "size": size, "count": count, "images": []},
            actions=[{"key": "retry", "label": "重试生成", "kind": "send_prompt", "style": "primary",
                      "prompt": f"请用相同配置和模板「{template['name']}」重新生成海报。"}],
        ), context)
        logger.warning("poster_generate failed: %s", message)
        return {
            "success": False, "ok": False, "code": "image_generation_failed",
            "blockId": image_block_id, "message": message,
            "next": "生图失败已在卡片上提示并可重试；用一两句话如实告知用户失败原因，不要编造图片。",
        }

    model_name = _text(images[0].get("model"), 80)
    primary = images[0]
    caption = " · ".join(part for part in [title, template["name"], model_name,
                                           f"{ratio_label} · {resolution_label}", f"{len(images)} 张"] if part)
    block_subtitle = "已完成，可查看原图或换一张" if not failures else f"已完成 {len(images)}/{count} 张，部分生成失败"
    actions = [
        {"key": "regenerate", "label": "换一张", "kind": "send_prompt", "style": "primary",
         "prompt": f"请用相同配置和模板「{template['name']}」重新生成一张海报。"},
    ]
    extra: dict[str, Any] = {
        "images": images,
        "model": model_name,
        "objectPath": primary.get("objectPath", ""),
        "ratio": ratio,
        "resolution": resolution_label,
        "size": size,
        "count": count,
    }
    if failures:
        extra["failures"] = failures
    written, werr = await _write_block(_image_block(
        block_id=image_block_id, title=f"海报生成结果 · {template['name']}", subtitle=block_subtitle,
        alt=alt, caption=caption, state="done", template=template,
        percent=100, stage="已完成", elapsed=elapsed, src=str(primary["src"]),
        extra=extra, actions=actions,
    ), context)
    if not written:
        return {"success": False, "ok": False, "code": "block_write_failed", "blockId": image_block_id,
                "imageUrl": primary["src"], "message": f"海报已生成但结果卡片更新失败：{werr}"[:500]}
    return {
        "success": True, "ok": True, "blockId": image_block_id, "imageUrl": primary["src"],
        "images": [item["src"] for item in images], "generatedCount": len(images), "failedCount": len(failures),
        "objectPath": primary.get("objectPath", ""), "templateId": template["id"], "templateName": template["name"],
        "model": model_name, "ratio": ratio_label, "resolution": resolution_label, "size": size, "count": count,
        "elapsedSeconds": elapsed, "templateNote": template_note,
        "next": "海报已生成并显示在 image 卡片中（含查看原图与换一张）。用一两句话告诉用户已生成及所用模板、比例/分辨率/张数，不要复述提示词或贴出长 URL。" + (" 部分图片生成失败，请如实告知成功/失败张数。" if failures else ""),
    }


async def generate_poster_image(*, prompt: str, context: "CapabilityExecutionContext", size: str | None = None) -> dict[str, Any]:
    """Single seam around the existing MOVO image-generation service (patched in tests)."""
    from app.services.image_generation import generate_image_asset
    kwargs: dict[str, Any] = {
        "prompt": prompt,
        "user_id": context.user_id or "anonymous",
        "output_spec": {"main_id": context.tenant_id},
        "file_prefix": "poster_image",
    }
    if size:
        kwargs["size"] = size
    return await generate_image_asset(**kwargs)


def poster_generate_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "drawerBlockId": {
                "type": "string",
                "description": "Optional block id of the submitted config-drawer (for example poster_config_drawer_ab12). Omit to let the tool find the newest submitted config-drawer in this conversation.",
            },
            "imageBlockId": {
                "type": "string",
                "description": "Block id of the streamed image card that you rendered with ui_block (state running) right before calling this tool; e.g. poster_image_card_ab12. Omit only if you did not pre-render one.",
            },
            "templateId": {"type": "string", "description": "Optional template id override (tpl-aurora / tpl-editorial / tpl-festival). Normally omit: the chosen template is read from the submitted drawer."},
            "ratio": {"type": "string", "enum": ["3:4", "1:1", "4:3"], "description": "Optional aspect-ratio override. Normally omit: read from the drawer."},
            "resolution": {"type": "string", "enum": ["1k", "2k"], "description": "Optional resolution override. Normally omit: read from the drawer."},
            "count": {"type": "integer", "minimum": 1, "maximum": 4, "description": "Optional image count override. Normally omit: read from the drawer."},
            "styleHint": {"type": "string", "maxLength": 500, "description": "Optional extra visual style hint from the user."},
            "fields": {"type": "object", "description": "Optional field overrides; normally omitted because the tool reads the confirmed drawer response.", "additionalProperties": True},
            "formBlockId": {"type": "string", "description": "Legacy fallback only: inline config form block id."},
            "choiceBlockId": {"type": "string", "description": "Legacy fallback only: template choice block id."},
        },
        "additionalProperties": False,
    }


__all__ = ["POSTER_TEMPLATES", "build_poster_prompt", "poster_generate", "poster_generate_input_schema", "generate_poster_image"]
