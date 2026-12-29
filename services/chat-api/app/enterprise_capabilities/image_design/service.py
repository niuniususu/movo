"""Generic image-design capability: prepare a confirmed Brief, then generate images.

Public capability entries:
  image_design.prepare@v1  -> text/document/reference-image sources -> standard config-drawer
  image_design.generate@v1 -> only a submitted config-drawer -> image block + AssetHub deliverables

The module knows nothing about travel; poster_generate is the travel-specific adapter.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import secrets
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from app.enterprise_capabilities.blocks.service import ui_block
from app.movo_ui import blocks as block_hub

from .brief import (
    brief_snapshot,
    drawer_steps,
    infer_category_from_fields,
    infer_category_from_text,
    merge_derived_fields,
    missing_fields,
    normalize_fields,
    normalize_options,
    normalize_options_dict,
    template_strict,
    text_value,
)
from .engine import TICK_SECONDS, DesignGenerationPlan, run_design_generation
from .extract import (
    ExtractionInvalidJSON,
    ExtractionRequestFailed,
    ExtractionUnavailable,
    analyze_reference_proposal,
    extract_proposal,
)
from .presets import (
    RESOLUTION_LABELS,
    RATIO_SIZES,
    category_presets,
    get_category,
    get_template,
    list_templates,
    recommended_template_id,
)
from .sources import resolve_document_source, resolve_reference_images

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)
SCHEMA = "image_design.v1"
DEFAULT_IMAGE_BLOCK_ID = "image_design_image_card"
DEFAULT_DRAWER_PREFIX = "image_design_drawer_"
PREPARE_FOLLOW_UP = "我已确认设计需求，请按所选风格与参数生成。"
MAX_SOURCE_COUNT = 12


def _failure(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"success": False, "ok": False, "code": code, "message": message, **extra}


async def _persist_block(raw: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    turn = context.turn_context if isinstance(getattr(context, "turn_context", None), dict) else {}
    agent_key = str(turn.get("agent_key") or turn.get("agentKey") or "").strip()
    agent_version = turn.get("agent_version")
    if isinstance(agent_version, bool) or not isinstance(agent_version, int):
        agent_version = None
    return await block_hub.upsert_block(
        raw,
        main_id=str(context.tenant_id or ""),
        user_id=str(context.user_id or ""),
        conversation_id=str(context.conversation_id or ""),
        message_id=str(getattr(context, "message_id", "") or ""),
        tool_call_id=str(getattr(context, "action_id", "") or ""),
        action_id=str(getattr(context, "action_id", "") or ""),
        agent_key=agent_key,
        agent_version=agent_version,
    )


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


async def _list_conversation_blocks(context: "CapabilityExecutionContext") -> list[dict[str, Any]]:
    try:
        blocks = await block_hub.list_blocks(
            context.conversation_id,
            main_id=context.tenant_id,
            user_id=context.user_id,
            limit=200,
        )
    except Exception:  # noqa: BLE001 - discovery is best effort
        return []
    return [item for item in blocks if isinstance(item, dict)]


async def _latest_block_of_type(context: "CapabilityExecutionContext", types: tuple[str, ...]) -> dict[str, Any] | None:
    candidates = [item for item in await _list_conversation_blocks(context) if str(item.get("type") or "") in types]
    if not candidates:
        return None
    submitted = [item for item in candidates if isinstance(item.get("response"), dict)]
    return (submitted or candidates)[-1]


async def _latest_image_design_drawer(context: "CapabilityExecutionContext") -> dict[str, Any] | None:
    candidates: list[dict[str, Any]] = []
    for item in await _list_conversation_blocks(context):
        if str(item.get("type") or "") != "config-drawer":
            continue
        payload = item.get("payload")
        marker = payload.get("imageDesign") if isinstance(payload, dict) else None
        if isinstance(marker, dict) and marker.get("schema") == SCHEMA:
            candidates.append(item)
    return candidates[-1] if candidates else None


async def _write_image_block(block: dict[str, Any], context: "CapabilityExecutionContext") -> tuple[bool, str]:
    result = await ui_block({"block": block}, context)
    if not isinstance(result, dict) or not result.get("success"):
        message = str((result or {}).get("message") or "block write failed")
        logger.warning("image design block write failed id=%s: %s", block.get("id"), message[:200])
        return False, message
    return True, ""


def _warning_for_llm(exc: Exception) -> str:
    if isinstance(exc, ExtractionUnavailable):
        return "chat_model_unavailable：当前租户没有可用的 Chat 模型或模型未返回结果，未能自动从文本/文档提取字段；请在确认卡中手动填写。"
    if isinstance(exc, ExtractionRequestFailed):
        return "llm_request_failed：调用 Chat 模型提取设计需求失败，未能自动提取字段；请在确认卡中核对或手动填写。"
    if isinstance(exc, ExtractionInvalidJSON):
        return "llm_invalid_json：模型返回内容不是合法 JSON，未能自动提取字段；请在确认卡中手动填写。"
    return f"llm_failed：自动提取需求失败（{type(exc).__name__}）；请在确认卡中手动填写。"


def _warning_for_vision(exc: Exception) -> str:
    if isinstance(exc, ExtractionUnavailable):
        return "vision_unavailable：当前没有可用的多模态视觉模型，或模型未返回参考图分析结果；请手动选择风格并填写文案。"
    if isinstance(exc, ExtractionInvalidJSON):
        return "vision_invalid_json：参考图分析返回的不是合法 JSON，已跳过该参考图；请手动确认风格与文案。"
    return f"vision_failed：参考图视觉分析失败（{type(exc).__name__}），已跳过该参考图；请手动确认。"


def _proposal_category(proposal: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(proposal, dict):
        return None
    return get_category(proposal.get("categoryId") or proposal.get("category") or "")


def _raw_options(args: dict[str, Any]) -> dict[str, Any]:
    raw = dict(args.get("options")) if isinstance(args.get("options"), dict) else {}
    for key in ("ratio", "resolution", "count"):
        if args.get(key) is not None:
            raw[key] = args.get(key)
    return raw


def _pick_template(
    category: dict[str, Any],
    args: dict[str, Any],
    llm_proposal: dict[str, Any] | None,
    ref_proposals: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    notes: list[str] = []
    requested = text_value(args.get("templateId") or args.get("styleId"), 80)
    if requested:
        template = template_strict(category, requested)
        if template:
            return template, notes
        notes.append(f"请求的风格「{requested}」不适用于{category['name']}，已改用推荐风格。")
    proposals: list[dict[str, Any] | None] = [llm_proposal, *ref_proposals]
    for proposal in proposals:
        if not isinstance(proposal, dict):
            continue
        template = template_strict(category, proposal.get("templateId") or proposal.get("styleId"))
        if template:
            return template, notes
    default_id = recommended_template_id(category)
    template = get_template(default_id)
    if template:
        return template, notes
    compatible = list_templates(str(category["id"]))
    if compatible:
        return compatible[0], notes
    raise RuntimeError(f"no compatible style for category {category.get('id')}")


def _combine_style_hint(args: dict[str, Any], llm_proposal: dict[str, Any] | None, ref_proposals: list[dict[str, Any]]) -> str:
    explicit = text_value(args.get("styleHint"), 500)
    if explicit:
        return explicit
    parts: list[str] = []
    for proposal in [llm_proposal, *ref_proposals]:
        if not isinstance(proposal, dict):
            continue
        hint = text_value(proposal.get("styleHint"), 200)
        if hint and hint not in parts:
            parts.append(hint)
    return text_value("；".join(parts), 500)


def _reference_template(
    category: dict[str, Any], ref_proposals: list[dict[str, Any]], refs: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Distill an uploaded reference image into a reusable, reference-derived template."""
    for proposal in ref_proposals:
        if not isinstance(proposal, dict):
            continue
        proposal_category = _proposal_category(proposal)
        if proposal_category and proposal_category["id"] != category["id"]:
            continue
        hint = text_value(proposal.get("styleHint"), 300)
        raw = proposal.get("template") if isinstance(proposal.get("template"), dict) else {}
        palette = text_value(raw.get("palette"), 300) or hint or "reference palette and contrast"
        composition = text_value(raw.get("composition"), 300) or hint or "reference composition and layout hierarchy"
        typography = text_value(raw.get("typography"), 300) or hint or "reference typography and hierarchy"
        name = text_value(raw.get("name"), 40) or "参考图模板"
        seed = f"{category['id']}|{hint}|{palette}|{composition}|{typography}".encode("utf-8")
        preview_url = ""
        if refs:
            preview_url = str((refs[0].get("source") or {}).get("url") or "")
        return {
            "id": "tpl-ref-" + hashlib.sha1(seed).hexdigest()[:6],
            "name": name,
            "mood": "参考图提炼 · 自定义模板",
            "description": text_value("由上传参考图提炼的专属模板：" + (hint or composition), 280),
            "palette": palette,
            "composition": composition,
            "typography": typography,
            "compatibleCategories": [category["id"]],
            "recommendedFor": [category["id"]],
            "previewUrl": preview_url,
            "isReferenceDerived": True,
        }
    return None


def _prepare_sources(
    request: str,
    doc_material: dict[str, Any] | None,
    refs: list[dict[str, Any]],
    explicit_fields: dict[str, Any],
    category: dict[str, Any],
) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    if request:
        sources.append({"kind": "text", "label": "需求文本", "summary": text_value(request, 280)})
    if doc_material:
        sources.append(dict(doc_material.get("source") or {}))
    for ref in refs:
        source = dict(ref.get("source") or {})
        if source:
            sources.append(source)
    if explicit_fields:
        names = [str(field.get("label") or field.get("name")) for field in category.get("fields") or [] if field.get("name") in explicit_fields]
        sources.append({"kind": "fields", "label": "直接填写字段", "summary": "、".join(names)[:280] or "用户直接提供的字段"})
    if not sources:
        sources.append({"kind": "category", "label": "业务分类预设", "summary": f"{category['name']} · {category.get('description') or ''}"[:280]})
    return sources[:MAX_SOURCE_COUNT]


def _analyze_reference_locally(raw: bytes) -> dict[str, Any] | None:
    """Deterministic local fallback when no multimodal vision model is configured.

    Extracts dominant palette, aspect ratio and where the image is light vs dark
    (layout weight) so an uploaded reference still yields a usable template.
    """
    try:
        from PIL import Image
        from collections import Counter

        image = Image.open(io.BytesIO(raw)).convert("RGB")
        width, height = image.size
        if width < 8 or height < 8:
            return None
        small = image.resize((96, 96))
        quantized = small.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
        palette = quantized.getpalette() or []
        counts = Counter(quantized.getdata())
        colors: list[str] = []
        total = sum(counts.values()) or 1
        for index, _count in counts.most_common(5):
            r = palette[index * 3] if index * 3 < len(palette) else 0
            g = palette[index * 3 + 1] if index * 3 + 1 < len(palette) else 0
            b = palette[index * 3 + 2] if index * 3 + 2 < len(palette) else 0
            share = round(100 * counts[index] / total)
            colors.append(f"#{r:02x}{g:02x}{b:02x}({share}%)")
        gray = small.convert("L")
        gw, gh = gray.size
        pixels = gray.load()

        def mean_region(x0: int, y0: int, x1: int, y1: int) -> float:
            values = [pixels[x, y] for y in range(y0, y1) for x in range(x0, x1)]
            return sum(values) / max(1, len(values))

        thirds = [round(mean_region(0, i * gh // 3, gw, (i + 1) * gh // 3)) for i in range(3)]
        halves = [round(mean_region(0, 0, gw // 2, gh)), round(mean_region(gw // 2, 0, gw, gh))]
        avg = round(mean_region(0, 0, gw, gh))
        ratio = width / max(1, height)
        if ratio < 0.9:
            orientation = "portrait"
        elif ratio > 1.1:
            orientation = "landscape"
        else:
            orientation = "square"
        brightest = max(range(3), key=lambda i: thirds[i])
        region_name = ["upper third", "middle third", "lower third"][brightest]
        contrast = "high-contrast" if max(thirds) - min(thirds) > 40 else "balanced"
        return {
            "width": width, "height": height, "ratio": round(ratio, 2),
            "orientation": orientation, "colors": colors, "thirdsLuma": thirds,
            "halvesLuma": halves, "averageLuma": avg, "brightestRegion": region_name,
            "contrast": contrast,
        }
    except Exception as exc:  # noqa: BLE001 - analysis is best effort
        logger.warning("image design prepare: local reference analysis failed: %s", str(exc)[:200])
        return None


async def _local_reference_template(category: dict[str, Any], refs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Build a reference-derived template from local image analysis (no vision model needed)."""
    if not refs:
        return None
    path = str(((refs[0].get("vision") or {}).get("object_path") or "")).strip()
    if not path:
        return None
    try:
        from app.utils.oss_uploader import AliyunOSSUploader

        raw = await asyncio.to_thread(AliyunOSSUploader().read_bytes, path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("image design prepare: local reference read failed: %s", str(exc)[:200])
        return None
    analysis = _analyze_reference_locally(raw or b"")
    if not analysis:
        return None
    colors = "、".join(analysis["colors"][:4])
    palette = (
        f"reference palette extracted locally: {colors}; overall luma {analysis['averageLuma']} "
        f"({analysis['contrast']})"
    )
    composition = (
        f"{analysis['orientation']} layout {analysis['width']}x{analysis['height']} (ratio {analysis['ratio']}); "
        f"luma by third top/middle/bottom = {analysis['thirdsLuma'][0]}/{analysis['thirdsLuma'][1]}/{analysis['thirdsLuma'][2]}, "
        f"left/right = {analysis['halvesLuma'][0]}/{analysis['halvesLuma'][1]}; brightest region is the {analysis['brightestRegion']}. "
        "Place the headline and main visual to mirror this light/dark distribution and keep the reference's breathing room."
    )
    typography = (
        "mirror the reference's type hierarchy: high-contrast display headline with compact supporting copy; "
        "keep text legible on phone screens (local analysis cannot read exact fonts)"
    )
    seed = f"{category['id']}|{analysis['colors']}|{analysis['ratio']}|{analysis['thirdsLuma']}".encode("utf-8")
    return {
        "id": "tpl-ref-" + hashlib.sha1(seed).hexdigest()[:6],
        "name": "参考图模板",
        "mood": "参考图本地提炼 · 配色与版式",
        "description": f"由上传参考图本地分析提炼的专属模板：主色 {colors}；{analysis['orientation']} 版式；高光重心在 {analysis['brightestRegion']}。",
        "palette": palette,
        "composition": composition,
        "typography": typography,
        "compatibleCategories": [category["id"]],
        "recommendedFor": [category["id"]],
        "previewUrl": str((refs[0].get("source") or {}).get("url") or ""),
        "isReferenceDerived": True,
        "analysisSource": "local-palette-layout",
    }


async def image_design_prepare(
    arguments: dict[str, Any],
    context: "CapabilityExecutionContext",
    *,
    db: Any | None = None,
    llm: Any | None = None,
    vision: Any | None = None,
    save_block: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
    parse_wait_seconds: float | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Build one editable, unconfirmed Brief from any mix of text, document and images."""
    args = arguments if isinstance(arguments, dict) else {}
    warnings: list[str] = []
    request = str(args.get("request") or "").strip()[:4000]
    explicit_fields = args.get("fields") if isinstance(args.get("fields"), dict) else {}
    category_raw = args.get("categoryId") or args.get("category") or ""
    explicit_category: dict[str, Any] | None = None
    if category_raw:
        explicit_category = get_category(category_raw)
        if explicit_category is None:
            choices = [{"id": item["id"], "name": item["name"], "example": item.get("example", "")} for item in category_presets()]
            return _failure(
                "invalid_category",
                f"未识别的业务分类「{str(category_raw)[:60]}」。",
                categories=choices,
                next="请从 travel / tech / food / social 中选择业务分类后重试。",
            )

    doc_material, error = await resolve_document_source(
        args, context, db=db, parse_wait_seconds=parse_wait_seconds, sleep=sleep, monotonic=monotonic,
    )
    if error:
        return error
    refs, ref_errors = await resolve_reference_images(args, context, db=db)
    if ref_errors:
        first = ref_errors[0]
        return {**first, "errors": ref_errors}
    if doc_material:
        doc_source = doc_material.get("source") or {}
        doc_source["summary"] = str(doc_source.get("summary") or "")[:420]
        if doc_material.get("truncated"):
            warnings.append("document_truncated：文档较长，仅读取前 48000 字用于需求提取，请在确认卡中核对。")

    guessed = infer_category_from_text(
        request, (doc_material or {}).get("markdown") or "",
    ) or infer_category_from_fields(explicit_fields)
    candidate_category = explicit_category or (get_category(guessed) if guessed else None)

    llm_proposal: dict[str, Any] | None = None
    explicit_norm_now = normalize_fields(candidate_category, explicit_fields) if candidate_category else {}
    needs_llm = bool(doc_material) or bool(
        request and (candidate_category is None or missing_fields(candidate_category, explicit_norm_now))
    )
    if needs_llm:
        try:
            llm_proposal = await extract_proposal(
                request=request,
                filename=str((doc_material or {}).get("filename") or ""),
                markdown=str((doc_material or {}).get("markdown") or ""),
                forced_category_id=str(explicit_category["id"]) if explicit_category else "",
                hint_category_id=str(candidate_category["id"]) if candidate_category else "",
                context=context,
                llm=llm,
            )
        except Exception as exc:  # noqa: BLE001 - model failure is an explicit warning, not a fake brief
            logger.warning("image design prepare: extraction failed: %s", str(exc)[:240])
            warnings.append(_warning_for_llm(exc))
            llm_proposal = None

    llm_category = _proposal_category(llm_proposal)
    ref_proposals: list[dict[str, Any]] = []
    if refs:
        active_vision = vision
        if active_vision is None:
            try:
                from app.services.vision import VisionService

                active_vision = VisionService()
            except Exception as exc:  # noqa: BLE001
                logger.warning("image design prepare: vision init failed: %s", str(exc)[:200])
                warnings.append(_warning_for_vision(ExtractionUnavailable(str(exc))))
        if active_vision is not None:
            hint_category = explicit_category or llm_category or candidate_category
            for ref in refs:
                try:
                    proposal = await analyze_reference_proposal(
                        vision=active_vision,
                        image=ref.get("vision") or {},
                        context=context,
                        hint_category_id=str((hint_category or {}).get("id") or ""),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("image design prepare: reference analysis failed: %s", str(exc)[:240])
                    warnings.append(_warning_for_vision(exc))
                    continue
                if not isinstance(proposal, dict):
                    warnings.append(_warning_for_vision(ExtractionInvalidJSON("invalid proposal")))
                    continue
                ref_proposals.append(proposal)
                source = ref.get("source")
                if isinstance(source, dict):
                    summary = text_value(proposal.get("styleHint"), 240)
                    if not summary:
                        summary = text_value(proposal.get("notes"), 240)
                    if summary:
                        source["summary"] = summary

    category = explicit_category or llm_category
    if category is None:
        for proposal in ref_proposals:
            category = _proposal_category(proposal)
            if category:
                break
    if category is None:
        category = candidate_category
    if category is None:
        choices = [{"id": item["id"], "name": item["name"], "example": item.get("example", "")} for item in category_presets()]
        return _failure(
            "category_required",
            "还无法判断这次要做哪类视觉设计，请先确认业务分类。",
            categories=choices,
            warnings=warnings,
            next="请用一句话问用户：是要做旅游、科技产品、餐饮美食，还是社媒营销海报？收到回答后带 categoryId 再调用 image_design_prepare。",
        )

    layers: list[Any] = []
    for proposal in ref_proposals:
        proposal_category = _proposal_category(proposal)
        if proposal_category and proposal_category["id"] == category["id"]:
            layers.append(proposal.get("fields"))
    if isinstance(llm_proposal, dict) and llm_category and llm_category["id"] == category["id"]:
        layers.append(llm_proposal.get("fields"))
    fields = merge_derived_fields(category, layers, explicit_fields)

    ref_template = _reference_template(category, ref_proposals, refs)
    if ref_template is None and refs:
        ref_template = await _local_reference_template(category, refs)
    try:
        picked_template, template_notes = _pick_template(category, args, llm_proposal, ref_proposals)
    except RuntimeError as exc:
        return _failure("invalid_category", str(exc), next="请检查分类预设后重试。")
    template = ref_template or picked_template
    warnings.extend(template_notes)
    style_hint = _combine_style_hint(args, llm_proposal, ref_proposals)
    options = normalize_options_dict(_raw_options(args))
    sources = _prepare_sources(request, doc_material, refs, explicit_fields, category)
    missing = missing_fields(category, fields)
    snapshot = brief_snapshot(
        category, template, fields, options, style_hint,
        sources=sources, missing=missing, warnings=warnings,
    )
    if ref_template:
        snapshot["refTemplate"] = ref_template
    block_id = f"{DEFAULT_DRAWER_PREFIX}{secrets.token_hex(4)}"
    block = {
        "id": block_id,
        "type": "config-drawer",
        "state": "pending",
        "meta": {
            "title": f"设计需求确认 · {category['name']}",
            "subtitle": "已整理提取结果，请选择风格并确认文案与规格",
            "tone": "info",
        },
        "payload": {
            "entryLabel": "设计配置",
            "followUpPrompt": PREPARE_FOLLOW_UP,
            # Sent when the user reopens this submitted drawer, changes values
            # and submits again: regenerate directly from the same drawer
            # instead of starting a new prepare/confirm round.
            "resubmitPrompt": (
                "我已修改设计配置并重新提交（同一张设计确认块的本次提交）。"
                "请直接调用 image_design_generate，drawerBlockId 使用本次 [块提交] 的 blockId，"
                "按本次提交的模板、文案和参数重新生成，不要再次调用 image_design_prepare，也不要新建配置块。"
            ),
            "steps": drawer_steps(
                category, template["id"], fields, options, style_hint,
                extra_templates=[ref_template] if ref_template else None,
            ),
            "imageDesign": snapshot,
            # Declarative mirror: the generic chat-edit path keeps the brief
            # snapshot in sync with the edited form values without knowing what
            # an "imageDesign" snapshot is.
            "mirrors": {
                "imageDesign": {
                    "templateId": {"source": "templateId"},
                    "fields": {"source": "fields", "exclude": ["styleHint"]},
                    "styleHint": {"source": "fields.styleHint"},
                    "options": {"source": "options"},
                },
            },
        },
    }
    writer = save_block if save_block is not None else (lambda raw: _persist_block(raw, context))
    try:
        saved = await writer(block)
    except block_hub.BlockError as exc:
        logger.warning("image design prepare: block rejected: %s", exc.code)
        return _failure("block_persist_failed", f"设计需求确认卡保存失败：{exc.message or exc.code}")
    except Exception as exc:  # noqa: BLE001
        logger.exception("image design prepare: block save failed")
        return _failure("block_persist_failed", f"设计需求确认卡保存失败：{type(exc).__name__}")
    saved_id = block_id
    if isinstance(saved, dict):
        saved_id = str(saved.get("id") or saved.get("_id") or block_id)
    return {
        "success": True,
        "ok": True,
        "blockId": saved_id,
        "drawerBlockId": saved_id,
        "blockType": "config-drawer",
        "state": "pending",
        "categoryId": category["id"],
        "categoryName": category["name"],
        "templateId": template["id"],
        "templateName": template["name"],
        "referenceTemplate": ref_template,
        "fields": fields,
        "options": {key: options[key] for key in ("ratio", "resolution", "count")},
        "missingRequired": snapshot["missingRequired"],
        "sources": sources,
        "warnings": warnings,
        "brief": snapshot,
        "next": (
            "已生成标准 config-drawer 设计确认抽屉（state=pending，尚未确认）。请用一两句话请用户点右上角「设计配置」或对话卡片，"
            "选择风格、核对/补齐字段并提交；收到该卡的 [块提交] 前不要调用 image_design_generate，也不要自行确认。"
            + (" 有缺失必填项，用户需在表单里补齐。" if missing else "")
        ),
        "__movo_ui": {"v": 2, "type": "block", "blockId": saved_id},
    }


def _strict_options(raw: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    ratio_raw = text_value(raw.get("ratio"), 16).lower()
    if ratio_raw and ratio_raw not in RATIO_SIZES:
        return None, "比例只能是 3:4、1:1 或 4:3。"
    resolution_raw = text_value(raw.get("resolution"), 16).lower()
    if resolution_raw and resolution_raw not in RESOLUTION_LABELS:
        return None, "清晰度只能是 1k 或 2k。"
    count_raw = raw.get("count")
    if count_raw not in (None, ""):
        try:
            count_value = int(float(str(count_raw).strip()))
        except (TypeError, ValueError):
            return None, "张数必须是 1、2 或 4。"
        if count_value not in (1, 2, 4):
            return None, "张数必须是 1、2 或 4。"
    normalized = normalize_options_dict(raw)
    return normalized, ""


async def image_design_generate(
    arguments: dict[str, Any],
    context: "CapabilityExecutionContext",
    *,
    write_block: Callable[[dict[str, Any], "CapabilityExecutionContext"], Awaitable[tuple[bool, str]]] | None = None,
    image_fn: Callable[..., Awaitable[dict[str, Any]]] | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    tick_seconds: float = TICK_SECONDS,
) -> dict[str, Any]:
    """Generate only from one submitted, owned image_design config-drawer."""
    args = arguments if isinstance(arguments, dict) else {}
    image_block_id = text_value(args.get("imageBlockId"), 64)
    if not image_block_id:
        existing = await _latest_block_of_type(context, ("image",))
        # Reuse only a card produced by the SAME assistant message (retries
        # inside one turn). A new generation turn — including one started by
        # editing/resubmitting the design config — gets its own image card so
        # earlier results stay intact and the new card can show live progress.
        current_message = str(getattr(context, "message_id", "") or "")
        existing_message = str((existing or {}).get("messageId") or "")
        reuse = bool(existing) and (not current_message or existing_message == current_message)
        image_block_id = (
            str((existing or {}).get("id") or "")
            if reuse
            else f"image_design_image_{secrets.token_hex(4)}"
        )
    if not block_hub.BLOCK_ID_RE.match(image_block_id):
        return _failure("invalid_block_id", "imageBlockId is invalid")

    explicit_drawer = text_value(args.get("drawerBlockId"), 64)
    drawer_doc: dict[str, Any] | None = None
    if explicit_drawer:
        drawer_doc = await _read_owned_block(explicit_drawer, context)
        if drawer_doc is None:
            return _failure(
                "config_drawer_not_found",
                f"未找到配置抽屉块 {explicit_drawer}，请让用户打开右上角「设计配置」并提交。",
            )
        if str(drawer_doc.get("type") or "") != "config-drawer":
            return _failure("invalid_design_drawer", "drawerBlockId 指向的不是标准 config-drawer 设计确认卡。")
    else:
        drawer_doc = await _latest_image_design_drawer(context)
        if drawer_doc is None:
            return _failure(
                "config_drawer_not_found",
                "未找到 image_design 的设计确认抽屉，请先调用 image_design_prepare 让用户确认需求。",
                next="先调用 image_design_prepare 生成待确认的 config-drawer，再等用户提交；不要直接凭空生成。",
            )
    drawer_payload = drawer_doc.get("payload") if isinstance(drawer_doc.get("payload"), dict) else {}
    marker = drawer_payload.get("imageDesign")
    if not isinstance(marker, dict) or marker.get("schema") != SCHEMA:
        return _failure("invalid_design_drawer", "该 config-drawer 不是 image_design 的确认卡，不能用于通用生图。")
    drawer_id = str(drawer_doc.get("id") or explicit_drawer or "")
    response = drawer_doc.get("response")
    if not isinstance(response, dict):
        return _failure(
            "config_drawer_not_submitted",
            "用户尚未在设计确认抽屉中点击生成，不能生成图片。",
            blockId=drawer_id,
            next="请让用户在右上角「设计配置」里核对文案、选择风格并提交；收到含 [块提交] 的消息后再调用 image_design_generate。",
        )
    values = response.get("values") if isinstance(response.get("values"), dict) else {}
    if not values:
        return _failure("config_drawer_not_submitted", "设计确认抽屉还没有有效的提交内容。", blockId=drawer_id)

    category = get_category(marker.get("categoryId"))
    if category is None:
        return _failure("invalid_category", "确认卡中的业务分类无效，请重新调用 image_design_prepare。", blockId=drawer_id)
    template_raw = text_value(values.get("templateId"), 60)
    if not template_raw:
        return _failure("template_required", "确认卡没有选择视觉风格，请重新打开设计配置后选择。", blockId=drawer_id)
    reference_template = marker.get("refTemplate") if isinstance(marker.get("refTemplate"), dict) else None
    template = None
    if (
        isinstance(reference_template, dict)
        and str(reference_template.get("id") or "") == template_raw
        and str(category["id"]) in [str(item) for item in (reference_template.get("compatibleCategories") or [])]
    ):
        template = reference_template
    else:
        template = template_strict(category, template_raw)
    if template is None:
        return _failure(
            "invalid_template",
            f"所选风格「{template_raw[:60]}」不适用于{category['name']}，请重新打开设计配置选择兼容风格。",
            blockId=drawer_id,
        )
    raw_fields = values.get("fields") if isinstance(values.get("fields"), dict) else {}
    if not isinstance(values.get("fields"), dict):
        return _failure("invalid_fields", "确认卡未提交有效的字段内容，请重新打开设计配置核对。", blockId=drawer_id)
    if "styleHint" in raw_fields:
        style_hint = text_value(raw_fields.get("styleHint"), 500)
    else:
        style_hint = text_value(marker.get("styleHint"), 500)
    fields_input = {key: value for key, value in raw_fields.items() if key != "styleHint"}
    fields = normalize_fields(category, fields_input)
    missing = missing_fields(category, fields)
    if missing:
        labels = [str(field.get("label") or field.get("name")) for field in category.get("fields") or [] if field.get("name") in missing]
        return _failure(
            "required_fields_missing",
            "以下必填信息还没有填写：" + "、".join(labels) + "。请在设计配置里补齐后再生成。",
            blockId=drawer_id,
            missingRequired=[{"name": name, "label": label} for name, label in zip(missing, labels)],
        )
    options, option_error = _strict_options(values.get("options") if isinstance(values.get("options"), dict) else {})
    if options is None:
        return _failure("invalid_options", option_error, blockId=drawer_id)
    sources = marker.get("sources") if isinstance(marker.get("sources"), list) else []
    category_name = str(category.get("name") or category["id"])
    plan = DesignGenerationPlan(
        category=category,
        template=template,
        fields=fields,
        ratio=options["ratio"],
        resolution=options["resolution"],
        count=options["count"],
        size=options["size"],
        image_block_id=image_block_id,
        title=text_value(fields.get("title"), 80) or str(category.get("defaultTitle") or "精选内容"),
        noun=str(category.get("artifactNoun") or "海报"),
        producer_name="image_design_generate",
        filename_prefix="design",
        prompt_for=lambda index: compose_prompt(category, template, fields, style_hint, options, index),
        style_hint=style_hint,
        sources=[item for item in sources if isinstance(item, dict)],
        tick_seconds=tick_seconds,
    )
    writer = write_block or _write_image_block
    generator = image_fn or generate_design_image
    result = await run_design_generation(
        plan, context, write_block=lambda block: writer(block, context), image_fn=generator,
        sleep=sleep, monotonic=monotonic,
    )
    if isinstance(result, dict) and result.get("success"):
        result["drawerBlockId"] = drawer_id
        result["sources"] = plan.sources
        result["categoryId"] = category["id"]
        result["categoryName"] = category_name
        result["styleHint"] = style_hint
    return result


def compose_prompt(category: dict[str, Any], template: dict[str, Any], fields: dict[str, Any], style_hint: str, options: dict[str, Any], index: int) -> str:
    from .prompts import compose_design_prompt

    return compose_design_prompt(
        category, template, fields, style_hint,
        ratio=options["ratio"], resolution=options["resolution"], size=options["size"],
        count=int(options["count"]), index=index,
    )


async def generate_design_image(*, prompt: str, context: "CapabilityExecutionContext", size: str | None = None) -> dict[str, Any]:
    """Single seam around the existing configured image-generation service (patched in tests)."""
    from app.services.image_generation import generate_image_asset

    kwargs: dict[str, Any] = {
        "prompt": prompt,
        "user_id": context.user_id or "anonymous",
        "output_spec": {"main_id": context.tenant_id},
        "file_prefix": "design_image",
    }
    if size:
        kwargs["size"] = size
    return await generate_image_asset(**kwargs)


def image_design_prepare_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "request": {
                "type": "string", "maxLength": 4000,
                "description": "The user's own words for the visual request, e.g. '给云南 5 天 4 晚慢游线路做一张出发海报'. Pass the request verbatim; do not pre-write image-generation prompts or invent business facts.",
            },
            "categoryId": {
                "type": "string", "enum": ["travel", "tech", "food", "social"],
                "description": "Optional business category. Omit to let the tool infer it from the request/document/reference image; if it still cannot decide the tool asks a category question instead of guessing.",
            },
            "templateId": {
                "type": "string",
                "description": "Optional preferred style id (for example tpl-aurora, tpl-neon-grid, tpl-feast, tpl-social-pop). Usually omit: the recommended compatible style is preselected and the user can switch in the drawer.",
            },
            "fields": {
                "type": "object", "additionalProperties": True,
                "description": "Optional directly-provided category fields (for example title, dishes, highlights, product, features, cta). Explicit values override anything extracted from text/documents/images. The user can still edit them in the confirmation drawer.",
            },
            "styleHint": {
                "type": "string", "maxLength": 500,
                "description": "Optional extra visual direction from the user. Overrides automatically inferred style hints.",
            },
            "options": {
                "type": "object",
                "properties": {
                    "ratio": {"type": "string", "enum": ["3:4", "1:1", "4:3"]},
                    "resolution": {"type": "string", "enum": ["1k", "2k"]},
                    "count": {"type": "integer", "enum": [1, 2, 4]},
                },
                "additionalProperties": False,
                "description": "Optional output spec; defaults to 3:4, 1k, 1. Can also be passed as top-level ratio/resolution/count.",
            },
            "uploadKey": {
                "type": "string",
                "description": "Optional chat upload key of a document to read (the attachment object_path / chat_uploads._id). The tool waits briefly for the shared parser; or pass sourceArtifactId.",
            },
            "sourceArtifactId": {
                "type": "string",
                "description": "Optional assetId returned by the upload endpoint, alternative to uploadKey.",
            },
            "referenceImages": {
                "type": "array", "items": {"type": "string"}, "maxItems": 4,
                "description": "Optional reference image upload keys (chat_uploads._id) or http(s) image URLs. Vision extracts style direction and only clearly legible reusable copy; it never copies logos/watermarks.",
            },
            "ratio": {"type": "string", "enum": ["3:4", "1:1", "4:3"]},
            "resolution": {"type": "string", "enum": ["1k", "2k"]},
            "count": {"type": "integer", "enum": [1, 2, 4]},
        },
        "additionalProperties": False,
    }


def image_design_generate_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "drawerBlockId": {
                "type": "string",
                "description": "Optional block id of the submitted image_design config-drawer. Omit to use the newest image_design drawer in this conversation.",
            },
            "imageBlockId": {
                "type": "string",
                "description": "Optional image block id to stream progress into. Omit to reuse the newest image block or a stable default id.",
            },
        },
        "additionalProperties": False,
    }


__all__ = [
    "SCHEMA",
    "image_design_prepare",
    "image_design_generate",
    "image_design_prepare_input_schema",
    "image_design_generate_input_schema",
    "generate_design_image",
]
