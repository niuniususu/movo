from __future__ import annotations

import hashlib
import json
from typing import Any

from .contracts import CapabilityDefinition
from app.knowledge_references.capability import browse_definition
from app.execution_isolation.script_approval_policy import script_requires_approval
from app.enterprise_capabilities.data.script_environment_help import SCRIPT_ENVIRONMENT_HELP
from app.enterprise_capabilities.spreadsheets import workbook_input_schema
from app.enterprise_capabilities.content import (
    content_production_input_schema,
    content_production_output_schema,
)
from app.enterprise_capabilities.images import (
    image_generation_input_schema,
    image_generation_output_schema,
)
from app.enterprise_capabilities.presentation import (
    presentation_create_input_schema,
    presentation_create_output_schema,
)
from app.enterprise_capabilities.pdf_editing import (
    pdf_retain_pages_input_schema,
    pdf_retain_pages_output_schema,
)
from app.enterprise_capabilities.blocks.service import ui_block_input_schema
from app.enterprise_capabilities.poster.service import poster_generate_input_schema
from app.enterprise_capabilities.image_design.service import (
    image_design_generate_input_schema,
    image_design_prepare_input_schema,
)
from app.enterprise_capabilities.intake.service import intake_extract_brief_input_schema
from app.enterprise_capabilities.reviewer.service import review_check_input_schema
from app.enterprise_capabilities.trade.service import trade_compare_offers_input_schema
from app.business_pack_runtime.service import (
    business_pack_confirm_input_schema,
    business_pack_restart_input_schema,
    business_pack_status_input_schema,
    business_pack_update_block_input_schema,
)
from app.enterprise_capabilities.roadbook.service import roadbook_generate_input_schema
from app.enterprise_capabilities.roadbook.itinerary_ingest import roadbook_extract_plan_input_schema
from app.enterprise_capabilities.roadbook.fulfillment import roadbook_fulfillment_input_schema
from app.enterprise_capabilities.roadbook.booking import roadbook_booking_input_schema
from app.enterprise_capabilities.bid.service import (
    bid_start_input_schema,
    bid_section_input_schema,
    bid_finish_input_schema,
    bid_save_input_schema,
)
from .timeouts import (
    CONTENT_PRODUCTION_INACTIVITY_TIMEOUT_MS,
    CONTENT_PRODUCTION_TOTAL_TIMEOUT_MS,
    IMAGE_GENERATION_INACTIVITY_TIMEOUT_MS,
    IMAGE_GENERATION_TOTAL_TIMEOUT_MS,
    PRESENTATION_CREATION_INACTIVITY_TIMEOUT_MS,
    PRESENTATION_CREATION_TOTAL_TIMEOUT_MS,
)


def _object(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return schema


def _capability_result() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"success": {"type": "boolean"}},
        "required": ["success"],
        "additionalProperties": True,
    }


def _definition(
    *,
    capability_ref: str,
    tool_name: str,
    domain: str,
    display_name: str,
    description: str,
    input_schema: dict[str, Any],
    output_schema: dict[str, Any] | None = None,
    risk_level: str = "read",
    approval_required: bool = False,
    approval_argument: str = "",
    approval_values: tuple[str, ...] = (),
    timeout_ms: int = 30_000,
    timeout_mode: str = "fixed",
    inactivity_timeout_ms: int = 0,
    idempotent: bool = True,
    delivery_mode: str = "model_synthesized",
    consumes_execution_evidence: bool = False,
) -> CapabilityDefinition:
    payload = {
        "capability_ref": capability_ref,
        "tool_name": tool_name,
        "domain": domain,
        "display_name": display_name,
        "description": description,
        "input_schema": input_schema,
        "output_schema": output_schema or _capability_result(),
        "risk_level": risk_level,
        "approval_required": approval_required,
        "approval_argument": approval_argument,
        "approval_values": approval_values,
        "timeout_ms": timeout_ms,
        "timeout_mode": timeout_mode,
        "inactivity_timeout_ms": inactivity_timeout_ms,
        "idempotent": idempotent,
        "delivery_mode": delivery_mode,
        "consumes_execution_evidence": consumes_execution_evidence,
    }
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]
    scopes = ("capabilities:read",) if risk_level == "read" else ("capabilities:write",)
    return CapabilityDefinition(version=f"cap-{digest}", required_scopes=scopes, **payload)


class InternalCapabilityCatalog:
    """Product capability inventory. It contains no legacy agent or graph objects."""

    def __init__(self) -> None:
        artifact = _object({
            "object_path": {"type": "string"}, "url": {"type": "string"},
            "signed_url": {"type": "string"}, "filename": {"type": "string"},
            "content_type": {"type": "string"}, "size": {"type": "integer", "minimum": 0},
        })
        calculation = _object({
            "name": {"type": "string", "minLength": 1},
            "type": {"type": "string", "enum": [
                "count", "sum", "avg", "min", "max", "count_where",
                "share_where", "ratio", "subtract", "rank",
            ]},
            "field": {"type": "string"},
            "condition": {"type": "object"},
            "numerator": {}, "denominator": {}, "left": {}, "right": {},
            "order": {"type": "string", "enum": ["asc", "desc"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        }, ("name", "type"))
        per_item_calculation = _object({
            "name": {"type": "string", "minLength": 1},
            "type": {"type": "string", "enum": ["subtract", "ratio", "rank"]},
            "field": {"type": "string"},
            "left": {}, "right": {}, "numerator": {}, "denominator": {},
            "order": {"type": "string", "enum": ["asc", "desc"]},
        }, ("name", "type"))
        self._definitions = (
            _definition(
                capability_ref="skills.install_skillhub@v1",
                tool_name="skillhub_install",
                domain="skills",
                display_name="安装 SkillHub Skill",
                description=(
                    "Install a Skill from SkillHub into the current user's personal Skills. "
                    "Call this only when the user explicitly asks to install a SkillHub coordinate, "
                    "for example @publisher/skill-name. Pass that exact coordinate; optionally pass "
                    "an exact version. If the request also contains skillhub.cn/install/skillhub.md, "
                    "treat it as installation guidance and call this tool directly instead of fetching "
                    "that page or printing CLI commands. The tool downloads through MOVO, validates the package, and "
                    "uses the same personal Skill persistence path as ZIP installation. Never use "
                    "this tool to create an organization Skill."
                ),
                input_schema=_object({
                    "coordinate": {
                        "type": "string", "minLength": 1, "maxLength": 258,
                        "description": "Exact SkillHub coordinate, such as @publisher/skill-name, or a public slug.",
                    },
                    "version": {
                        "type": "string", "maxLength": 32,
                        "description": "Optional exact SkillHub version. Omit to install the latest version.",
                    },
                }, ("coordinate",)),
                risk_level="write",
                approval_required=False,
                timeout_ms=120_000,
            ),
            _definition(
                capability_ref="knowledge.search@v1", tool_name="knowledge_search", domain="knowledge",
                display_name="企业知识检索",
                description="Search enterprise-specific knowledge; use web_search for external information when appropriate. Search authorized knowledge through original documents and, when enabled for answers, Wiki and graph in parallel. Returns evidence, not a generated answer. Synthesize an answer from supported original passages and cite their exact citation_link with Markdown links such as [1](#knowledge-source=document%3Achunk); cite each factual claim or table row with the passage that supports it, not a different row; do not cite every candidate. Derived Wiki/graph content is not independent corroboration. Respect branches status and truncation. Read original documents with knowledge_read_document for missing details. Continue Wiki pages with query=wiki:<page-id> and nextQuery; explore graph with query=graph:<entity name>. Disabled answer branches must not be bypassed. Tenant, identity and selected document scope are injected by MOVO.",
                input_schema=_object({
                    "query": {"type": "string", "minLength": 1},
                    "top_n": {"type": "integer", "minimum": 1, "maximum": 20},
                    "rerank": {"type": "boolean"},
                }, ("query",)),
                timeout_ms=90_000,
            ),
            browse_definition(_definition, _object),
            _definition(
                capability_ref="knowledge.read_document@v1", tool_name="knowledge_read_document", domain="knowledge",
                display_name="读取指定知识文档",
                description=(
                    "Read an explicitly selected, authorized MOVO knowledge document in source order. "
                    "Use the scope and source_id supplied in user materials, directory listings, or the active Skill. Read every page by passing "
                    "next_cursor.offset and next_cursor.char_offset until has_more is false. "
                    "This reads ordered text rather than similarity-search snippets. If parsing failed or text is unavailable, it parses the authorized original on demand; learning status does not prevent reading."
                ),
                input_schema=_object({
                    "scope": {"type": "string", "enum": ["personal", "organization"]},
                    "source_id": {"type": "string", "minLength": 1},
                    "offset": {"type": "integer", "minimum": 0},
                    "char_offset": {"type": "integer", "minimum": 0},
                    "max_chars": {"type": "integer", "minimum": 1000, "maximum": 5000},
                }, ("scope", "source_id")),
            ),
            _definition(
                capability_ref="document.review_source@v1", tool_name="document_review_source", domain="document",
                display_name="读取原文位置",
                description="Read the authenticated original DOCX as numbered paragraph and table-cell text blocks for source-grounded review. Continue with next_offset until has_more is false. This does not regenerate or edit the Word file.",
                input_schema=_object({
                    "artifact": artifact,
                    "offset": {"type": "integer", "minimum": 0},
                    "max_chars": {"type": "integer", "minimum": 1000, "maximum": 20000},
                }, ("artifact",)),
            ),
            _definition(
                capability_ref="document.annotate@v1", tool_name="document_annotate", domain="document",
                display_name="批注原文副本",
                description="Create a commented copy of an authenticated original DOCX. Each comment must state the concrete issue, an actionable proposed revision, and the applicable rule text; criterion_ref is only an optional rule identifier, never a substitute for its content. Every finding must quote exact source text. Only uniquely verified ranges become comments; unlocated findings are returned separately.",
                input_schema=_object({
                    "artifact": artifact,
                    "source_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                    "findings": {"type": "array", "minItems": 1, "maxItems": 100, "items": _object({
                        "source_block_id": {"type": "string", "minLength": 1},
                        "source_quote": {"type": "string", "minLength": 1},
                        "criterion_ref": {"type": "string"},
                        "criterion_text": {"type": "string", "minLength": 1},
                        "finding": {"type": "string", "minLength": 1},
                        "suggested_revision": {"type": "string", "minLength": 1},
                    }, ("source_block_id", "source_quote", "criterion_text", "finding", "suggested_revision"))},
                    "filename": {"type": "string"},
                }, ("artifact", "source_sha256", "findings")),
                timeout_ms=120_000, idempotent=False,
            ),
            _definition(
                capability_ref="document.parse@v1", tool_name="document_parse", domain="document",
                display_name="读取材料", description="Parse referenced PDF, DOCX, XLSX, PPTX, CSV, Markdown or text documents through MOVO's document service.",
                input_schema=_object({"artifacts": {"type": "array", "items": artifact, "minItems": 1}, "purpose": {"type": "string"}}, ("artifacts",)),
                timeout_ms=120_000,
            ),
            _definition(
                capability_ref="document.extract_resources@v1", tool_name="document_extract_resources", domain="document",
                display_name="提取材料资源", description="Extract stable image, URL and attachment references from uploaded or parsed material.",
                input_schema=_object({
                    "artifacts": {"type": "array", "items": artifact, "minItems": 1},
                    "resource_types": {"type": "array", "items": {"type": "string", "enum": ["images", "urls", "attachments"]}},
                    "purpose": {"type": "string"},
                }, ("artifacts",)), timeout_ms=120_000,
            ),
            _definition(
                capability_ref="document.pdf_retain_pages@v1",
                tool_name="pdf_retain_pages",
                domain="document",
                display_name="精简 PDF 页面",
                description=(
                    "Create a new PDF containing only explicitly selected one-based source pages. "
                    "First inspect the source with document_parse and decide keep_pages yourself from the user's audience and content requirements; "
                    "this Tool performs no semantic selection. It preserves selected pages in their original source order, never rewrites page content, "
                    "never overwrites the source PDF, and returns the single final derived PDF artifact."
                ),
                input_schema=pdf_retain_pages_input_schema(artifact),
                output_schema=pdf_retain_pages_output_schema(),
                timeout_ms=120_000,
            ),
            _definition(
                capability_ref="vision.extract_facts@v1", tool_name="image_extract_facts", domain="vision",
                display_name="图片事实提取", description="Use MOVO's governed vision service to extract facts from referenced images.",
                input_schema=_object({"images": {"type": "array", "items": artifact, "minItems": 1}, "question": {"type": "string"}}, ("images",)),
                timeout_ms=120_000,
            ),
            _definition(
                capability_ref="research.collect_url@v1", tool_name="web_collect", domain="research",
                display_name="网页采集", description="Collect explicit HTTP(S) URLs with MOVO's bounded direct fetcher. It reads ordinary HTML/text, downloads remote documents and images as governed artifacts, and uses Firecrawl only as an optional fallback for blocked, JavaScript-only, or empty pages.",
                input_schema=_object({"urls": {"type": "array", "items": {"type": "string", "format": "uri"}, "minItems": 1, "maxItems": 10}}, ("urls",)),
                timeout_ms=120_000,
            ),
            _definition(
                capability_ref="research.search_web@v1", tool_name="external_search", domain="research",
                display_name="外部搜索 Provider", description="Internal MOVO search-provider primitive used by DSH native web_search. It is not exposed as a second model-facing search tool.",
                input_schema=_object({
                    "queries": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1, "maxItems": 8},
                    "max_results_per_query": {"type": "integer", "minimum": 1, "maximum": 20},
                }, ("queries",)), timeout_ms=120_000,
            ),
            _definition(
                capability_ref="research.progressive@v1", tool_name="progressive_research", domain="research",
                display_name="渐进式深度研究",
                description="Use for complex public-web research that needs multiple sources, comparison across dimensions, coverage-gap analysis, or an explicit judgment that the evidence is sufficient. This capability plans search queries, evaluates evidence after every round, and continues with refined queries until the evidence is sufficient or the bounded research budget is reached. For one bounded factual or current lookup, use web_search instead.",
                input_schema=_object({
                    "query": {"type": "string", "minLength": 1},
                    "max_rounds": {"type": "integer", "minimum": 1, "maximum": 6},
                    "max_results_per_query": {"type": "integer", "minimum": 1, "maximum": 20},
                    "freshness_days": {"type": "integer", "minimum": 1, "maximum": 3650},
                    "language": {"type": "string"},
                }, ("query",)), timeout_ms=300_000,
            ),
            _definition(
                capability_ref="data.compute_metrics@v1", tool_name="compute_metrics", domain="data",
                display_name="确定性指标计算", description="Compute deterministic aggregate and per-record metrics over structured records; do not estimate missing values. For per-record subtract or ratio, pass operands as field references such as {field: actual_amount}; these are accepted in either calculations or per_item_calculations.",
                input_schema=_object({
                    "records": {"type": "array", "items": {}},
                    "calculations": {"type": "array", "items": calculation},
                    "per_item_calculations": {"type": "array", "items": per_item_calculation},
                }, ("records", "calculations")),
            ),
            _definition(
                capability_ref="artifact.table_generate@v1", tool_name="table_generate", domain="artifact",
                display_name="生成电子表格", description="Render a governed XLSX artifact from a structured workbook specification using MOVO's spreadsheet service. Set delivery_scope=final only when the user explicitly requests a spreadsheet/data attachment; set delivery_scope=intermediate when a downstream workflow needs XLSX but the user did not request it as a separate attachment. Tables or charts embedded inside a report, article, presentation, or ordinary answer do not authorize a separate spreadsheet artifact.",
                input_schema=_object({
                    "workbook": workbook_input_schema(), "filename": {"type": "string"},
                    "delivery_scope": {"type": "string", "enum": ["final", "intermediate"]},
                }, ("workbook", "delivery_scope")), timeout_ms=120_000,
            ),
            _definition(
                capability_ref="presentation.create@v1", tool_name="presentation_create", domain="presentation",
                display_name="生成PPT",
                description="Create one complete presentation through MOVO's governed PresentationPipeline. Each slide is a full-page generated image; text inside it is not an individually editable text box. Pass only the business brief, exact slide count when explicitly requested, audience and design intent; never construct, guess, export, or trial internal Blueprint JSON yourself. The Tool owns story planning, page composition, visuals, quality checks, HTML preview and slide-image Blueprint persistence. When accepted=true, use the single returned presentation artifact and do not call artifact_export to create another deck.",
                input_schema=presentation_create_input_schema(),
                output_schema=presentation_create_output_schema(),
                timeout_ms=PRESENTATION_CREATION_TOTAL_TIMEOUT_MS,
                timeout_mode="activity",
                inactivity_timeout_ms=PRESENTATION_CREATION_INACTIVITY_TIMEOUT_MS,
                consumes_execution_evidence=True,
            ),
            _definition(
                capability_ref="artifact.export@v1", tool_name="artifact_export", domain="artifact",
                display_name="导出交付物", description="Export an already-authored deliverable: render final Markdown to DOCX, PDF or Markdown; render a structured workbook to XLSX; or compile an existing MOVO presentation Blueprint to PPTX. If an earlier tool already returned a user-facing downloadable artifact, deliver that artifact without exporting it again. A file written only to a DSH workspace is not a downloadable artifact; use its supported delivery flow instead of passing a workspace or temporary path as blueprint_object_path. For PPTX export, blueprint_object_path must come from an existing MOVO presentation Blueprint owned by the current user. Never use this Tool to create a presentation, invent a Blueprint, probe Blueprint schemas, or generate intermediate files; use presentation_create for every user request to create a deck.",
                input_schema=_object({
                    "format": {"type": "string", "enum": ["docx", "pdf", "md", "pptx", "xlsx"]},
                    "markdown": {"type": "string"}, "blueprint_object_path": {"type": "string"},
                    "workbook": workbook_input_schema(),
                    "filename": {"type": "string"}, "title": {"type": "string"},
                    "skip_cover": {"type": "boolean"}, "skip_toc": {"type": "boolean"},
                }, ("format",)), timeout_ms=300_000,
            ),
            _definition(
                capability_ref="content.produce@v1", tool_name="content_production", domain="content",
                display_name="内容生产",
                description="Use MOVO's governed long-form production pipeline only when the requested deliverable needs document-scale structure, writing-style governance, illustrations, validation/rewrite, or long-form assembly. Decide semantically from the complete delivery requirements, never from keywords such as email, report, article, or summary. Produce ordinary short content yourself without this tool. The pipeline supports only single-pass long-form and sectional ultra-long-form production, and automatically consumes research evidence produced earlier in the same execution. Return its Markdown faithfully; do not rewrite it. When accepted=true, the governed deliverable is final for this user message and must not be independently re-measured or regenerated. When accepted=false, use acceptance.reasons and retry only when retry_allowed=true.",
                input_schema=content_production_input_schema(),
                output_schema=content_production_output_schema(),
                timeout_ms=CONTENT_PRODUCTION_TOTAL_TIMEOUT_MS,
                timeout_mode="activity",
                inactivity_timeout_ms=CONTENT_PRODUCTION_INACTIVITY_TIMEOUT_MS,
                delivery_mode="authoritative_markdown",
                consumes_execution_evidence=True,
            ),
            _definition(
                capability_ref="image.generate@v1", tool_name="generate_images", domain="image",
                display_name="生成图片",
                description="Generate and persist real image assets through MOVO's administrator-configured image model. This is one provider-neutral capability: never choose or name Qwen, OpenAI, Azure, or another provider. Use it whenever the user asks for actual images, illustrations, or article visuals; do not substitute image suggestions or prompts. Submit one distinct image specification per requested image, then embed each returned Markdown image reference at its intended placement. If the user asks only for image ideas or prompts, answer directly without this tool.",
                input_schema=image_generation_input_schema(),
                output_schema=image_generation_output_schema(),
                timeout_ms=IMAGE_GENERATION_TOTAL_TIMEOUT_MS,
                timeout_mode="activity",
                inactivity_timeout_ms=IMAGE_GENERATION_INACTIVITY_TIMEOUT_MS,
            ),
            _definition(
                capability_ref="document.transform@v1", tool_name="document_transform", domain="document",
                display_name="文档保真翻译", description="Translate an existing DOCX or XLSX artifact while preserving its structure and formatting through MOVO's tested in-place translation service.",
                input_schema=_object({
                    "artifact": artifact, "source_language": {"type": "string"},
                    "target_language": {"type": "string"}, "filename": {"type": "string"},
                }, ("artifact", "source_language", "target_language")), timeout_ms=300_000,
            ),
            _definition(
                capability_ref="document.fill_form@v1", tool_name="table_fill", domain="document",
                display_name="填写文档表单", description="Fill an existing DOCX or XLSX template with user-provided facts while preserving formatting through MOVO's tested form service.",
                input_schema=_object({
                    "artifact": artifact, "facts": {"type": "string", "minLength": 1},
                    "overwrite": {"type": "boolean"}, "filename": {"type": "string"},
                }, ("artifact", "facts")), risk_level="write", timeout_ms=300_000, idempotent=False,
            ),
            _definition(
                capability_ref="data.run_script@v1", tool_name="run_script", domain="data",
                display_name="Code execution", description="Run ordinary Python or a run(inputs, context) plugin in MOVO's governed execution environment. When the task sandbox is enabled, all calls in the current turn share one writable work_dir; create intermediate files there and use output_dir for files to deliver. Current-turn attachments are available on every invocation. A manually selected packaged Skill is available in read-only skill_dir. In ordinary Python use input_files[0]['local_path'] (or input_dir) instead of searching the filesystem. UTF-8 stdout is supported directly; do not Base64-wrap text. Network access follows deployment policy; CPU, memory, files and artifact upload are governed. " + SCRIPT_ENVIRONMENT_HELP + " Set delivery_scope=final only when the user explicitly requested the generated file; use intermediate when the file only carries data into later workflow steps.",
                input_schema=_object({
                    "environment": {"type": "string", "minLength": 1, "maxLength": 256,
                                    "description": "Use default for ordinary code, or skill:<exact invoked Skill name> for its package. Required on every call, including after Skill invocation. Use default for independent steps such as validation. Report only the environment confirmed by execution_environment.actual. Save intermediate files in work_dir before switching."},
                    "code": {"type": "string", "minLength": 1, "description": "Ordinary Python is accepted directly. Use work_dir for downloads and intermediate files shared across calls; output_dir is per-call for deliverables. Use input_files for attachments, skill_dir for a selected packaged Skill, and inputs for supplied data. UTF-8 print output is returned directly."},
                    "data": {"type": "object"},
                    "files": {"type": "array", "items": artifact},
                    "delivery_scope": {"type": "string", "enum": ["final", "intermediate"]},
                }, ("code", "delivery_scope", "environment")), risk_level="dangerous",
                approval_required=script_requires_approval(),
                timeout_ms=210_000, idempotent=False,
            ),
            _definition(
                capability_ref="business_agent.invoke@v1",
                tool_name="call_business_agent",
                domain="agent",
                display_name="调用业务子 Agent",
                description=(
                    "Delegate a sub-task to another business agent that is bound to the current business agent, "
                    "and return that sub-agent's final answer. Pass the bound agent's exact key and a clear, "
                    "self-contained task description. Use only the bound agents listed in the business instructions. "
                    "The sub-agent runs with its own instructions, knowledge scope and tools in a separate conversation."
                ),
                input_schema=_object({
                    "agent_key": {"type": "string", "minLength": 1, "maxLength": 48},
                    "task": {"type": "string", "minLength": 1, "maxLength": 20000},
                }, ("agent_key", "task")),
                risk_level="write",
                timeout_ms=300_000,
                idempotent=False,
            ),
            _definition(
                capability_ref="ui.block@v1", tool_name="ui_block", domain="ui",
                display_name="渲染业务块",
                description=(
                    "Render or update one structured MOVO business block in the conversation: KPI/metric cards, tables, comparison tables, charts, checklists, risk lists, task/progress cards, confirm cards, choice cards, forms, authorization cards, feedback cards, action cards, artifact entry cards, citations, error/retry cards and more. "
                    "Use it when a structured card is clearly better than plain prose (metrics, multi-row data, progress, deliverables) or when the user must confirm, choose or fill something. Do not wrap ordinary short answers in a block. "
                    "One call renders exactly one block. Pass a complete envelope as block: {\"block\":{id,type,meta?,state?,payload,actions?}}; type must be one of the whitelisted block types and payload holds type-specific JSON data only (no HTML shells or scripts). "
                    "Reuse the same id to update a block in place: seq/version increment automatically; always reuse the blockId returned by the tool, which may be conversation-scoped when the requested id is already used in another conversation. Omit state to use the type default (content blocks default to done; interaction blocks to pending; task blocks to running); state must be allowed for the chosen type. "
                    "Interaction blocks (confirm/choice/clarify/form/slots/auth/feedback) stay pending until the user submits on the card: the server records the response and sets state=submitted, so never set submitted yourself and do not re-upsert that id afterwards. "
                    "Actions may send a prompt, open/export an artifact, open a plain http/https URL, copy text, open an inline panel, or dismiss. Use op='remove' with blockId to delete a block. "
                    "After upsert the user already sees the block: reply with a brief summary, do not repeat the whole payload and do not expose the tool JSON or blockId."
                ),
                input_schema=ui_block_input_schema(),
                risk_level="write", timeout_ms=30_000, idempotent=False,
            ),
            _definition(
                capability_ref="poster.generate@v1", tool_name="poster_generate", domain="artifact",
                display_name="生成旅行海报",
                description=(
                    "Render real travel poster images from the user-confirmed config-drawer (the top-right poster configuration drawer) and its chosen template. Call ONLY after the [块提交] message for the poster config-drawer arrived; also render the running image block with ui_block first and pass its imageBlockId. "
                    "The tool reads templateId, options {ratio 3:4|1:1|4:3, resolution 1k|2k, count 1|2|4} and the confirmed fields from the config-drawer response, builds a Chinese poster prompt, maps the options to real pixel sizes and generates count images while streaming progress on that image block (running percent/stage -> done with payload.images). "
                    "Requires an active image_generation model in the admin model center. If the drawer is missing/not submitted, returns success=false with a next hint - ask the user to open the top-right config button and submit first, never invent generation. "
                    "After success reply with one or two sentences naming the template and ratio/resolution/count; do not repeat the prompt or paste image URLs."
                ),
                input_schema=poster_generate_input_schema(),
                risk_level="write", timeout_ms=600_000, idempotent=False,
            ),
            _definition(
                capability_ref="image_design.prepare@v1", tool_name="image_design_prepare", domain="artifact",
                display_name="准备视觉设计需求（多入口 Brief）",
                description=(
                    "Turn a user's visual-design request or uploaded material into one editable Design Brief and render the standard config-drawer for user confirmation. Use this generic package for posters/cover/key visuals across travel, tech/food and social marketing; do not treat travel posters as the only use case. "
                    "Pass request (the user's words), optional categoryId (travel|tech|food|social; omit to infer), optional fields already given by the user, optional styleHint and options {ratio 3:4|1:1|4:3, resolution 1k|2k, count 1|2|4}. "
                    "It can also read one uploaded document via uploadKey/sourceArtifactId and up to four referenceImages (owned chat image upload keys or http(s) URLs). Documents go through the shared parse pipeline; reference images use the configured multimodal model for style direction and only clearly legible reusable copy. "
                    "Explicit fields override extracted values. The tool lists missing required fields; the user picks a compatible style, edits copy and fills gaps in the top-right '设计配置' config-drawer. If the category cannot be inferred it returns code=category_required with choices and asks the user instead of guessing. "
                    "It NEVER generates images and NEVER marks the Brief confirmed. After success reply in one or two sentences asking the user to open the design card/top-right 设计配置 and submit; only call image_design_generate after the [块提交] message for that drawer."
                ),
                input_schema=image_design_prepare_input_schema(),
                risk_level="write", timeout_ms=120_000, idempotent=False,
            ),
            _definition(
                capability_ref="image_design.generate@v1", tool_name="image_design_generate", domain="artifact",
                display_name="按已确认需求生成视觉设计图片",
                description=(
                    "Generate final visual-design images from ONLY the user-submitted image_design config-drawer created by image_design_prepare. Call ONLY after the [块提交] message for that design drawer arrived. "
                    "It reads the owned drawer by drawerBlockId (or the newest image_design drawer in this conversation), requires categoryId/templateId/fields/options from the submitted response, and refuses pending, missing, incompatible or incomplete submissions with explicit codes (config_drawer_not_submitted, required_fields_missing, invalid_template, invalid_options). Never bypass the drawer by passing fields/template overrides. "
                    "It builds the category-specific prompt via the shared prompt composer, calls the configured image-generation model, streams progress into one standard image block (running percent/stage -> done with payload.images, template/category ids and per-image asset ids), retries failures and registers each image in AssetHub as a deliverable. "
                    "Optionally pass imageBlockId to choose the streamed image block. After success reply with one or two sentences naming the category, style and ratio/resolution/count; do not repeat prompts or paste long URLs."
                ),
                input_schema=image_design_generate_input_schema(),
                risk_level="write", timeout_ms=600_000, idempotent=False,
            ),

            _definition(
                capability_ref="intake.extract_brief@v1", tool_name="intake_extract_brief", domain="artifact",
                display_name="按字段契约抽取结构化 Brief",
                description=(
                    "Schema-driven generic intake shared by every base business agent. Pass schema.fields (name/label/type/required/options/description), the user's request, optional explicit fields, and optionally markdown or an owned uploadKey/sourceArtifactId. Explicit fields always win. A configured chat model fills only missing values from the request and document; never invent values. Returns fields, missingRequired, sources, warnings and extraction mode. It never confirms a Brief and never renders UI: pass the result to a standard config-drawer and ask the user to confirm. When the model is unavailable it still returns explicit/local values with a clear warning."
                ),
                input_schema=intake_extract_brief_input_schema(),
                risk_level="read", timeout_ms=120_000, idempotent=False,
            ),
            _definition(
                capability_ref="review.check@v1", tool_name="review_check", domain="artifact",
                display_name="按评审标准检查交付物",
                description=(
                    "Generic criteria-driven reviewer for drafts, plans, reports, offers or any text artifact. Pass content, one or more criteria ({id,label,description,required} or plain strings), optional title/context/constraints. Returns verdict (pass|fail|needs_review), passed, blocking (failed required criteria), warnings, per-criterion items with a short verbatim evidence quote, summary and modelAvailable/degraded flags. It judges only; it never rewrites content and never invents evidence. If no chat model is available it degrades explicitly to needs_review and never guesses pass; tell the user to review manually or retry."
                ),
                input_schema=review_check_input_schema(),
                risk_level="read", timeout_ms=120_000, idempotent=False,
            ),
            _definition(
                capability_ref="trade.compare_offers@v1", tool_name="trade_compare_offers", domain="data",
                display_name="比较报价并给出交易推荐",
                description=(
                    "Generic deterministic Offer/trade comparison for any business. Pass offers with amount (unit price), currency, quantity, availability and optional validUntil/sourceUrl/attributes, plus optional requirements with category/currency/maxTotal/maxUnitAmount. Normalizes and filters unavailable, expired or over-budget offers, ranks available offers by lowest total, and returns offers, choices, pendingRequirementIds, pendingActions and warnings. It does not query suppliers, reserve inventory, place orders or take payments: offers must come from the caller or an external tool/MCP, and every choice needs human confirmation plus an external trade tool. Never present its result as live inventory or a completed booking."
                ),
                input_schema=trade_compare_offers_input_schema(),
                risk_level="read", timeout_ms=30_000, idempotent=True,
            ),

            _definition(
                capability_ref="business_pack.status@v1", tool_name="business_pack_status", domain="ui",
                display_name="查看业务包当前阶段与闸门",
                description=(
                    "Read the current business-pack stage for the current conversation and agent. Use only when the agent was created from a business pack or when the system mentions business_pack_status. "
                    "It returns the current stage id/title, allowed tools, allowed standard UI blocks, gate metadata and completed stages. It may reconcile an already-submitted gate into the runtime stage record, but it never executes task tools, writes user content or changes the agent configuration. "
                    "This is a read-only runtime helper and is not a replacement for normal task tools."
                ),
                input_schema=business_pack_status_input_schema(),
                risk_level="read", timeout_ms=30_000, idempotent=True,
            ),
            _definition(
                capability_ref="business_pack.restart@v1", tool_name="business_pack_restart", domain="ui",
                display_name="开始新一轮业务包任务",
                description=(
                    "Start a fresh business-pack run at stage 1 for the current agent and conversation. Use ONLY when the user explicitly starts a new independent task after a previous task completed; do not use it to bypass a pending confirmation or to fix a blocked tool call. "
                    "For follow-up edits or another output based on the previous result, stay in the current run. The previous confirmation block is intentionally invalidated for the new run. "
                    "Returns the fresh current stage and its allowed tools/blocks. It never generates artifacts or submits confirmations."
                ),
                input_schema=business_pack_restart_input_schema(),
                risk_level="write", timeout_ms=30_000, idempotent=False,
            ),
            _definition(
                capability_ref="business_pack.confirm@v1", tool_name="business_pack_confirm", domain="ui",
                display_name="按用户对话确认推进阶段闸门",
                description=(
                    "Apply the user's conversational confirmation to the current business-pack stage gate. "
                    "Call this when the user clearly confirms, approves, says to proceed, or explicitly asks to skip a confirmation "
                    "in natural language (for example '确认', '可以，就这样', '不用再问我，直接生成'). It is equivalent to the user clicking the stage's confirmation block: "
                    "the newest matching gate block (config-drawer / itinerary-plan / confirm / choice / form) is recorded as submitted with via=chat, "
                    "or, when the gate block was never rendered, a stage-level confirmation is recorded. Optional values carry edits the user confirmed in chat; "
                    "optional actionKey selects a gate action (defaults to the gate's first allowed action). "
                    "Also use it to re-confirm a block that a chat edit reset to pending (未提交): the merged draft values become the new submission and the gate passes again. "
                    "Never call it on the assistant's own assumption: only after the user actually confirmed or asked to skip. "
                    "Editing a configuration is NOT a confirmation: never call this tool in the same turn right after business_pack_update_block unless the user's own message explicitly asked to confirm or to regenerate with the new values. "
                    "The runtime rejects an assistant-initiated confirmation after an edit in the same turn (confirmation_required_after_edit): stop, tell the user what changed and that it is now unsubmitted, and wait for their confirmation. "
                    "After success continue with the next stage's tools directly and do not ask the user to click the card again."
                ),
                input_schema=business_pack_confirm_input_schema(),
                risk_level="write", timeout_ms=30_000, idempotent=True,
            ),
            _definition(
                capability_ref="business_pack.update_block@v1", tool_name="business_pack_update_block", domain="ui",
                display_name="按用户对话修改表单/卡片配置",
                description=(
                    "Edit an existing interaction block (config-drawer, itinerary-plan, confirm, choice, form ...) in place from natural-language instructions. "
                    "Use it whenever the user changes a form value in chat (for example '天数改成 6 天', '预算 8000', '换个胶片杂志模板', '第 2 天别去石林'). "
                    "For config-drawer pass fields/templateId/options; for itinerary-plan pass plan (full replacement) and/or trip/fields/templateId (metadata patch); "
                    "or pass a generic payload/values/meta patch. The shown card payload and the draft values are updated together, so the card immediately shows the new values. "
                    "Linked configuration blocks of the same conversation stay in sync (the roadbook config-drawer fields/template and the itinerary-plan trip fields/template are propagated to each other). "
                    "IMPORTANT: a chat edit resets the edited block (and any linked block) to state=pending (未提交): the previous submission is archived and no longer counts. "
                    "After the edit the user must confirm again — either in chat (call business_pack_confirm) or by re-submitting the card — before any downstream generation tool "
                    "(roadbook_generate / image_design_generate / ...) is allowed to run. Never call those generation tools on the old submission after an edit. "
                    "After editing, STOP and wait: briefly tell the user what changed and that the configuration is now unsubmitted, and ask them to confirm. "
                    "Do not call business_pack_confirm or any generation tool in the same turn; the runtime rejects it (confirmation_required_after_edit). "
                    "Only when the user's own message already explicitly asked to confirm / regenerate with the new values (for example '改完直接重新生成') may you call business_pack_confirm right after the edit and then continue. "
                    "The conversation has the highest priority: chat edits override the old card values."
                ),
                input_schema=business_pack_update_block_input_schema(),
                risk_level="write", timeout_ms=30_000, idempotent=False,
            ),
            _definition(
                capability_ref="roadbook.generate@v1", tool_name="roadbook_generate", domain="artifact",
                display_name="生成可编辑路书",
                description=(
                    "Render an editable HTML travel roadbook from the user-confirmed itinerary-plan block. Five templates: 手账拼贴 rb-journal / 路线图攻略 rb-route / 胶片杂志 rb-film / 水墨山河 rb-ink / 晴空假日 rb-pop. "
                    "Call ONLY after the user confirmed the itinerary, either by clicking the itinerary-plan confirm button ([块提交] actionKey=confirm) or by confirming in chat (business_pack_confirm). Pass planBlockId (the confirmed itinerary-plan block id). "
                    "The config-drawer is optional: when the user gave or changed requirements directly in chat, pass the final values in the `fields` argument (destination, startDate, days, travelers, budget, interests, pace, transport, notes, templateId) — chat values have the highest priority over any stored drawer/plan value. Without a submitted drawer the tool also derives fields from the confirmed plan's payload.trip. "
                    "The tool reads the plan from the confirmed block; it refuses (plan_not_confirmed) when the newest itinerary-plan has neither a confirm submission nor a chat confirmation. The template comes from templateId / fields.templateId / the drawer. It builds a route-map SVG illustration (real OSRM geometry when available), navigation section, day-by-day cards, budget/practical info and persists the result as an editable HTML artifact card. Use real information only; when unsure write '以官方为准'. "
                    "After success reply with 2-3 highlights, mention the template, and tell the user they can click the roadbook card to edit text, add comments, view versions or export. Never paste the HTML."
                ),
                input_schema=roadbook_generate_input_schema(),
                risk_level="write", timeout_ms=120_000, idempotent=False,
            ),
            _definition(
                capability_ref="roadbook.extract_plan@v1", tool_name="roadbook_extract_plan", domain="artifact",
                display_name="从上传的行程文档抽取行程规划",
                description=(
                    "Extract a structured TripPlan from an uploaded itinerary document or image that the platform has already parsed, and render the SAME standard itinerary-plan confirmation card used by the roadbook flow (block type itinerary-plan, state=pending, payload.plan + payload.trip + confirmLabel), returning a __movo_ui block directive. "
                    "Call this when the user uploaded an existing itinerary document/image (PDF, DOCX, TXT/MD, or image) and wants a roadbook, an itinerary plan, or to turn that document into a confirmable plan. Pass uploadKey (the attachment object_path / chat_uploads._id) or sourceArtifactId (the assetId returned by the upload endpoint); only the current tenant/user's uploads are readable. "
                    "The tool reads the platform parse result (parse_markdown / parse_status): if parsing is still pending it arms the shared parser, waits a few seconds, then returns code=parse_pending (retry later, do not loop); failed/unsupported parses return parse_failed / parse_unsupported; model failures return chat_model_unavailable / llm_request_failed / llm_invalid_json / llm_invalid_plan with clear messages. Never invent document content. "
                    "It ONLY renders the pending itinerary-plan card for user review; it NEVER confirms the plan and NEVER generates a roadbook. After success, reply in 1-2 sentences asking the user to open the 行程规划 card (or the top-right 配置 entry), check the plan, then click 「确认行程，生成路书」. Wait for the user's [块提交] with actionKey=confirm before calling roadbook_generate; a revise submission needs a new pending itinerary-plan card."
                ),
                input_schema=roadbook_extract_plan_input_schema(),
                risk_level="write", timeout_ms=120_000, idempotent=False,
            ),
            _definition(
                capability_ref="roadbook.fulfillment@v1", tool_name="roadbook_fulfillment", domain="artifact",
                display_name="生成行前费用与待预定清单",
                description=(
                    "Build a pre-trip procurement checklist from a user-CONFIRMED itinerary plan. Call ONLY after the itinerary-plan block was submitted with actionKey=confirm; pass planBlockId and plan equal to that confirmed block's payload.plan. "
                    "The tool derives hotel, train, ticket and transport requirements, queries the pluggable supplier adapters (this round MOCK offers only, not real-time prices/inventory), selects offers, computes per-currency totals, and saves a user-visible Markdown/JSON checklist artifact through AssetHub linked to the trip. "
                    "Returns requirements, offers, items, totals, failures, note and artifact (assetId/version). Never present mock offers as live availability; do not place orders or take payments. If a supplier fails, report the failures and still use the other offers."
                ),
                input_schema=roadbook_fulfillment_input_schema(),
                risk_level="write", timeout_ms=60_000, idempotent=False,
            ),
            _definition(
                capability_ref="roadbook.booking@v1", tool_name="roadbook_booking", domain="ui",
                display_name="路书行前预订（模拟）",
                description=(
                    "Offer mock booking choices right after a roadbook was generated, then render a done receipt. "
                    "Call op='options' with the confirmed planBlockId (and optional roadbookAssetId) AFTER roadbook_generate succeeded: it derives traffic / train / ticket / hotel requirements from the confirmed itinerary, prices them with LOCAL MOCK offers only, and renders a pending standard choice block (multiple) with followUpPrompt. "
                    "Tell the user the roadbook is ready and they can pick which items to book on the card; wait for its [块提交]. "
                    "After the user submitted that choice block, call op='book' with blockId = the submitted choice block id; it renders a terminal result-receipt block (state=done) listing the mock booking references, totals and the explicit mock disclaimer. "
                    "Everything is MOCK: never claim real availability, payment, ticketing or supplier contact; never place real orders; never create the receipt yourself without a submitted choice."
                ),
                input_schema=roadbook_booking_input_schema(),
                risk_level="write", timeout_ms=60_000, idempotent=False,
            ),
            _definition(
                capability_ref="bid.start@v1", tool_name="bid_start", domain="artifact",
                display_name="开始编写标书",
                description=(
                    "Start writing a bid document (标书) after the user has SUBMITTED the bid config-drawer and CONFIRMED the outline-plan block. "
                    "Call ONLY after the user clicked the outline confirm button: first render outline-plan (type=outline-plan, state=pending, payload.sections=[{id,title,summary,points,score,words,required}]) with ui_block and wait for its [块提交] with actionKey=confirm. "
                    "Pass drawerBlockId and outlineBlockId (or omit to use the newest blocks). The tool refuses with config_drawer_not_found / config_drawer_not_submitted / outline_block_not_found / outline_not_confirmed / outline_empty and NEVER creates a job before the outline is confirmed; a revise submission on the outline is not a confirmation. "
                    "On success it creates a bid job (template bid-gov / bid-tourism / bid-eng from the drawer, default bid-gov) and renders a task progress card; it returns jobId, taskBlockId, title, templateId, templateName and the normalised outline (id, title, score, words, summary). "
                    "Then write each chapter yourself in outline order: call bid_section(jobId, sectionId, html) once per chapter (HTML fragment only), and call bid_finish(jobId) after every chapter is written. Never expose jobId/taskBlockId or HTML to the user."
                ),
                input_schema=bid_start_input_schema(),
                risk_level="write", timeout_ms=60_000, idempotent=False,
            ),
            _definition(
                capability_ref="bid.section@v1", tool_name="bid_section", domain="artifact",
                display_name="写入标书章节",
                description=(
                    "Write one chapter body of the bid job started by bid_start. Pass jobId, sectionId and html (an HTML fragment with <h3>/<h4>/<p>/<ul>/<ol>/<li>/<table>/<strong>/<em>/<blockquote>/<small>; 30..30000 chars; no <html>/<body>/<script>/<style>/<iframe>/<img>, no inline styles). "
                    "The fragment is sanitized server-side (scripts/styles/iframes/forms and event handlers are stripped; only a tag/attribute whitelist survives) and stored once: writing the same section again returns section_already_written (no overwrite). "
                    "Each call refreshes the same task progress card with done/total, percent and the next running section, and returns done, total, percent, nextSectionId and next. Write chapters in outline order, one call per chapter; after the last one call bid_finish."
                ),
                input_schema=bid_section_input_schema(),
                risk_level="write", timeout_ms=60_000, idempotent=False,
            ),
            _definition(
                capability_ref="bid.finish@v1", tool_name="bid_finish", domain="artifact",
                display_name="完成标书并保存为可编辑文档",
                description=(
                    "Finalize the bid started by bid_start: requires every outline section to be written (otherwise returns sections_pending with pending ids). "
                    "It computes a draft self-assessment from word coverage (covered / partial / gap, score coverage), renders the complete self-contained HTML with the chosen template (cover, TOC, 投标函, qualification checklist, score index, chapters, quote response = budget × quoteRatio, service commitments, disclaimer) and returns an artifact directive so the runtime saves it as an editable HTML artifact (the user can edit text, add comments, view versions and export HTML/Word/PDF). "
                    "It also updates the task card to done/100% and renders four review blocks: metrics (score coverage), table (score index), risk-list (gaps to improve) and checklist (qualification items to verify manually). Review blocks are warnings only and never fail the call. "
                    "Returns review (coverage, coveredScore, totalScore, totalWords, targetWords, sections, gaps, qualifications), summary, chars, artifactTitle and next. Afterwards reply in 2-3 sentences: template, chapter count, coverage and the biggest gap; mention the editable artifact card; never paste the HTML and never present the self-assessment as an official evaluation result."
                ),
                input_schema=bid_finish_input_schema(),
                risk_level="write", timeout_ms=120_000, idempotent=False,
            ),
            _definition(
                capability_ref="bid.save@v1", tool_name="bid_save", domain="artifact",
                display_name="保存标书修订版本",
                description=(
                    "Save a revised version of an existing bid artifact. Use ONLY after the user submits [路书批注] comments on the generated bid: rewrite the complete HTML yourself (keep the self-contained inline CSS, no scripts, no external resources; change only what the comments ask), then call bid_save with artifactId (the original art_… id), title, html (1..250000 chars) and an optional summary (max 160 chars, default 修订版). "
                    "The returned artifact directive makes the runtime append a new version to the same artifact (ownership and version append are enforced by the runtime); no database access happens here. "
                    "Do not use bid_save for the first version — bid_finish saves it automatically."
                ),
                input_schema=bid_save_input_schema(),
                risk_level="write", timeout_ms=30_000, idempotent=False,
            ),
            _definition(
                capability_ref="report.start@v1", tool_name="report_start", domain="artifact",
                display_name="开始渐进报告",
                description=(
                    "Start a long-running market-insight report as a live preview job. Call this AFTER the first quick searches and BEFORE writing the long body. "
                    "Pass a title and an outline of sections; optionally pass a structured overview (summary, short HTML bullet points) the user can read immediately. "
                    "It returns a jobId and renders a live task card that stays 'running' while sections stream in. Then write each section's HTML body yourself and call report_section for each, followed by report_finish with the reference list. "
                    "Do not call this for a short answer or when the user only asks a quick factual question. Never mention jobId/pushToken in the visible reply."
                ),
                input_schema=_object({
                    "title": {"type": "string", "minLength": 1, "maxLength": 120},
                    "subtitle": {"type": "string", "maxLength": 200},
                    "brief": {"type": "string", "maxLength": 300, "description": "Scope / data cut-off note shown under the title."},
                    "outline": {"type": "array", "minItems": 1, "maxItems": 16, "items": _object({
                        "id": {"type": "string", "maxLength": 32, "description": "short lowercase slug; s1..sN when omitted"},
                        "title": {"type": "string", "minLength": 1, "maxLength": 120},
                    }, ("title",))},
                    "summary": {"type": "string", "maxLength": 12000, "description": "Structured overview as a short HTML fragment (e.g. <ul><li>…</li></ul>) with [S#] citations."},
                }, ("title", "outline")),
                risk_level="write", timeout_ms=30_000, idempotent=False,
            ),
            _definition(
                capability_ref="report.section@v1", tool_name="report_section", domain="artifact",
                display_name="写入报告章节（实时预览）",
                description=(
                    "Write one rendered section of the live report started by report_start. Pass jobId, sectionId and html (a self-contained HTML fragment: <h3>, <p>, <ul>, <table>…; no <script>, no <html>/<body>). "
                    "Every call pushes progress and refreshes the preview the user is already viewing; the job stays running until report_finish. "
                    "Write sections in order, calling this tool once per section. The page percent grows automatically; do not pass percent. "
                    "Make every number traceable: cite [S1]… inline and return the same ids in report_finish references."
                ),
                input_schema=_object({
                    "jobId": {"type": "string", "maxLength": 80, "description": "jobId returned by report_start; may be omitted to use the latest draft in this conversation."},
                    "sectionId": {"type": "string", "minLength": 1, "maxLength": 32},
                    "html": {"type": "string", "minLength": 1, "maxLength": 60000},
                    "note": {"type": "string", "maxLength": 300},
                }, ("sectionId", "html")),
                risk_level="write", timeout_ms=30_000, idempotent=False,
            ),
            _definition(
                capability_ref="report.finish@v1", tool_name="report_finish", domain="artifact",
                display_name="完成报告并保存为可编辑文档",
                description=(
                    "Finalize the live report: requires every section to be written (otherwise it returns sections_pending). "
                    "Pass the reference list (id like S1, title, url, publisher, date) so the document ends with a 参考文献 section. "
                    "It persists the final HTML as an editable artifact, marks the job done at 100% and returns citation warnings (ids cited but missing from references, or listed but unused). "
                    "Afterwards reply to the user briefly: key findings and data cut-off; do not repeat the whole report and do not expose jobId/pushToken."
                ),
                input_schema=_object({
                    "jobId": {"type": "string", "maxLength": 80},
                    "title": {"type": "string", "maxLength": 120},
                    "references": {"type": "array", "maxItems": 80, "items": _object({
                        "id": {"type": "string", "maxLength": 8},
                        "title": {"type": "string", "maxLength": 300},
                        "url": {"type": "string", "maxLength": 1000},
                        "publisher": {"type": "string", "maxLength": 120},
                        "date": {"type": "string", "maxLength": 40},
                    }, ("title",))},
                    "summary": {"type": "string", "maxLength": 12000, "description": "Optional final structured overview (replaces the one given at start)."},
                }),
                risk_level="write", timeout_ms=60_000, idempotent=False,
            ),
        )

    async def list_enabled(self, tenant_id: str, user_id: str) -> list[CapabilityDefinition]:
        del tenant_id, user_id
        return list(self._definitions)

    def definitions(self) -> tuple[CapabilityDefinition, ...]:
        return self._definitions
