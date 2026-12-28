"""poster_generate: travel adapter on top of the generic image_design package.

Flow (rendered with standard MOVO blocks):
  task (parse progress) -> poster config-drawer (templates + previews + ratio/resolution/count + dynamic form)
  -> poster_generate -> image (streamed progress, multi-image).

Template lookup and prompt composition come from image_design; generation,
retry, progress and AssetHub registration come from the shared generation
engine. This module only keeps the legacy poster config/form/choice contract.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.enterprise_capabilities.image_design.brief import normalize_options
from app.enterprise_capabilities.image_design.engine import (
    TICK_SECONDS,
    DesignGenerationPlan,
    design_image_block,
    run_design_generation,
)
from app.enterprise_capabilities.image_design.presets import (
    RATIO_LABELS,
    RATIO_SIZES,
    RESOLUTION_LABELS,
    get_category,
    legacy_poster_templates,
)
from app.enterprise_capabilities.image_design.prompts import compose_design_prompt
from app.movo_ui import blocks as block_hub

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

MAX_PROMPT_CHARS = 7000
DEFAULT_DRAWER_BLOCK_ID = "poster_config_drawer"
DEFAULT_FORM_BLOCK_ID = "poster_config_form"
DEFAULT_CHOICE_BLOCK_ID = "poster_template_choice"
DEFAULT_IMAGE_BLOCK_ID = "poster_image_card"
TICK_SECONDS = TICK_SECONDS

POSTER_TEMPLATES: list[dict[str, Any]] = legacy_poster_templates()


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
        import json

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
    return normalize_options(raw)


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
    """Backward-compatible travel-poster prompt, now composed by the generic package."""
    category = get_category("travel") or {}
    return compose_design_prompt(
        category, template, fields, style_hint,
        ratio=ratio, resolution=resolution, size=size, count=count, index=index,
    )


def _image_block(
    *,
    block_id: str,
    title: str,
    subtitle: str,
    alt: str,
    caption: str,
    state: str,
    template: dict[str, Any] | None,
    percent: int,
    stage: str,
    elapsed: int,
    src: str = "",
    extra: dict[str, Any] | None = None,
    actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return design_image_block(
        block_id=block_id,
        title=title,
        subtitle=subtitle,
        alt=alt,
        caption=caption,
        state=state,
        category=get_category("travel") or {"id": "travel", "name": "旅游出行"},
        template=template,
        percent=percent,
        stage=stage,
        elapsed=elapsed,
        src=src,
        extra=extra,
        actions=actions,
    )


async def _write_block(block: dict[str, Any], context: "CapabilityExecutionContext") -> tuple[bool, str]:
    from app.enterprise_capabilities.blocks.service import ui_block

    result = await ui_block({"block": block}, context)
    if not isinstance(result, dict) or not result.get("success"):
        message = str((result or {}).get("message") or "block write failed")
        return False, message
    return True, ""


async def poster_generate(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    """Generate posters from the user-confirmed config drawer (template, options and parsed fields)."""
    from app.enterprise_capabilities.poster import service as _self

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
    style_hint = _text(args.get("styleHint"), 500)
    category = get_category("travel") or {"id": "travel", "name": "旅游出行", "artifactNoun": "旅行海报"}
    plan = DesignGenerationPlan(
        category=category,
        template=template,
        fields=fields,
        ratio=ratio,
        resolution=resolution,
        count=count,
        size=size,
        image_block_id=image_block_id,
        title=title,
        noun="海报",
        producer_name="poster_generate",
        filename_prefix="poster",
        prompt_for=lambda index: build_poster_prompt(
            fields, template, style_hint,
            ratio=ratio, resolution=resolution, size=size, count=count, index=index,
        ),
        style_hint=style_hint,
        template_note=template_note,
    )
    return await run_design_generation(
        plan, context,
        write_block=lambda block: _self._write_block(block, context),
        image_fn=lambda **kwargs: _self.generate_poster_image(**kwargs),
    )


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
