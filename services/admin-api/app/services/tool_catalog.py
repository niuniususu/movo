"""Unified tool catalog for the admin console (T-0106a, GitHub #24).

The catalog is assembled from four sources:

* static platform metadata for the internal capabilities compiled by chat-api
  (``app/enterprise_capabilities/runtime/catalog.py``),
* the tenant's ``tool_controls`` rows (base-tool on/off switches),
* the tenant's organization DSH plugin installations (plugin tools — managed
  on the plugin page, listed here read-only),
* the tenant's organization ``external_tools`` rows (business HTTP/MCP tools,
  including their compiled ``askai_*`` allowlist names).

Only the admin API writes here; chat-api reads ``tool_controls`` at profile
compile time. Nothing in this module mutates data except the small helpers
exported for the route layer.

Effect timing: a base-tool switch is picked up by the next chat-api profile
compile (chat-api synchronises a long-lived conversation's profile at the next
turn boundary, and new conversations compile fresh). A turn whose profile was
already compiled keeps the tool set it started with.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from app.core.db import get_db
from app.services.organization_tools import organization_tool_query

TOOL_CONTROLS = "tool_controls"
PLUGINS = "dsh_plugin_installations"
EXTERNAL_TOOLS = "external_tools"

# Display order for the console's category tabs.
CATEGORIES: tuple[str, ...] = (
    "联网检索",
    "文档与文件",
    "视觉与媒体",
    "内容与演示",
    "数据与知识",
    "执行沙箱",
    "技能与扩展",
    "交互与编排",
    "业务工具",
    "插件工具",
)

# Availability values that make an installation's tools visible to chat-api
# (see ``app/dsh_runtime/profile/plugins.py``).
PLUGIN_USABLE_AVAILABILITY = frozenset({"session_exposed", "runtime_active", "verified"})

_BASE = ("base", "platform")


def _base(
    name: str,
    label: str,
    description: str,
    category: str,
    *,
    icon: str = "🧭",
    config_url: str | None = None,
    config_kind: str | None = None,
) -> dict[str, Any]:
    return {
        "key": name,
        "name": label,
        "label": label,
        "displayName": label,
        "businessGroup": "",
        "description": description,
        "category": category,
        "layer": _BASE[0],
        "source": _BASE[1],
        "deletable": False,
        "toggleable": True,
        "configurable": bool(config_url),
        "configUrl": config_url,
        "configKind": config_kind,
        "controlName": name,
        "allowlistName": name,
        "compiledName": name,
        "compiledNames": [name],
        "icon": icon,
    }


# Static metadata for every internal capability compiled by chat-api. The order
# below is the display order inside the "基础工具" section.
BASE_TOOL_META: tuple[dict[str, Any], ...] = (
    _base(
        "knowledge_search",
        "企业知识检索",
        "检索已授权的企业知识材料，返回带原文引用的证据；与网页搜索配合使用。",
        "数据与知识",
        icon="📚",
        config_url="/settings/knowledge",
        config_kind="knowledge",
    ),
    _base(
        "knowledge_browse",
        "浏览知识材料",
        "按目录浏览企业知识材料与 Wiki，定位可引用的原文。",
        "数据与知识",
        icon="📖",
        config_url="/settings/knowledge",
        config_kind="knowledge",
    ),
    _base(
        "knowledge_read_document",
        "读取指定知识文档",
        "按顺序读取指定知识文档的原文内容，支持分页继续读取。",
        "数据与知识",
        icon="📄",
        config_url="/settings/knowledge",
        config_kind="knowledge",
    ),
    _base(
        "compute_metrics",
        "确定性指标计算",
        "对结构化记录做聚合或逐条指标计算，不估算缺失值。",
        "数据与知识",
        icon="🧮",
    ),
    _base(
        "table_generate",
        "生成电子表格",
        "按结构化工作簿规格生成可下载的 XLSX 交付物。",
        "数据与知识",
        icon="📊",
    ),
    _base(
        "external_search",
        "外部搜索（web_search）",
        "联网搜索 Provider。运行时映射为模型可见的原生 web_search；停用后 web_search 不再出现在工具 Profile。",
        "联网检索",
        icon="🔎",
        config_url="/settings/external-search",
        config_kind="external-search",
    ),
    _base(
        "web_collect",
        "网页采集",
        "按显式 URL 直接抓取网页文本，或将远程文档、图片下载为受管附件。",
        "联网检索",
        icon="🌐",
    ),
    _base(
        "progressive_research",
        "渐进式深度研究",
        "面向复杂公开网页研究：多轮检索、证据评估与覆盖缺口分析。",
        "联网检索",
        icon="🔬",
    ),
    _base(
        "document_parse",
        "读取材料",
        "解析 PDF、DOCX、XLSX、PPTX、CSV、Markdown 或文本附件。",
        "文档与文件",
        icon="📑",
    ),
    _base(
        "document_extract_resources",
        "提取材料资源",
        "从上传或已解析的材料中提取图片、URL 与附件引用。",
        "文档与文件",
        icon="📎",
    ),
    _base(
        "document_review_source",
        "读取原文位置",
        "把原始 DOCX 读成带编号的段落与表格单元，供有出处的审阅。",
        "文档与文件",
        icon="🔍",
    ),
    _base(
        "document_annotate",
        "批注原文副本",
        "在原始 DOCX 副本上按精确定位生成批注，未定位的问题单独返回。",
        "文档与文件",
        icon="✍️",
    ),
    _base(
        "pdf_retain_pages",
        "精简 PDF 页面",
        "从 PDF 中按指定页码生成新的 PDF，保留所选页面及原顺序。",
        "文档与文件",
        icon="📕",
    ),
    _base(
        "document_transform",
        "文档保真翻译",
        "保真翻译已有 DOCX/XLSX 附件，保留结构与格式。",
        "文档与文件",
        icon="🌍",
    ),
    _base(
        "table_fill",
        "填写文档表单",
        "用给定事实填写已有 DOCX/XLSX 模板，保留格式。",
        "文档与文件",
        icon="📝",
    ),
    _base(
        "artifact_export",
        "导出交付物",
        "把已写好的 Markdown、工作簿或演示蓝图导出为 DOCX/PDF/Markdown/XLSX/PPTX。",
        "文档与文件",
        icon="📤",
    ),
    _base(
        "report_start",
        "渐进报告·开始",
        "为长报告创建实时预览任务：结构化速览先出，章节随后逐节补全（仍显示进行中与进度）。",
        "内容与演示",
        icon="📝",
    ),
    _base(
        "report_section",
        "渐进报告·写入章节",
        "把一节正文写入进行中的报告预览并推进任务进度。",
        "内容与演示",
        icon="✍️",
    ),
    _base(
        "report_finish",
        "渐进报告·完成",
        "收尾报告：校验章节与引用，保存为可在线编辑的 HTML 文档并完成任务。",
        "内容与演示",
        icon="✅",
    ),
    _base(
        "ui_block",
        "业务块渲染",
        "在对话里渲染或原地更新一个结构化业务块：指标卡、表格、图表、任务卡、确认卡、表单卡、操作卡、制品入口、引用来源等。",
        "内容与演示",
        icon="🧩",
    ),
    _base(
        "poster_generate",
        "生成旅行海报",
        "按右上角配置抽屉确认的模板、比例/分辨率/张数与行程字段，调用后台配置的图片生成模型产出海报（可多张）；进度实时更新在标准图片卡片上，支持查看原图与换一张。",
        "内容与演示",
        icon="🎨",
    ),
    _base(
        "roadbook_generate",
        "生成可编辑路书",
        "按配置抽屉选定的路书模板与行程需求，把规划好的每日行程渲染成带配图、路线图、导航信息与实用贴士的可编辑 HTML 路书产出物。",
        "内容与演示",
        icon="🗺️",
    ),
    _base(
        "bid_start",
        "开始编写标书",
        "在用户提交投标配置并确认标书大纲后创建编写任务、渲染进度卡，返回 jobId 与标准化章节大纲。",
        "内容与演示",
        icon="📑",
    ),
    _base(
        "bid_section",
        "写入标书章节",
        "把一章正文 HTML 清洗后写入进行中的标书任务，并原地刷新进度卡（按大纲顺序逐章调用）。",
        "内容与演示",
        icon="✍️",
    ),
    _base(
        "bid_finish",
        "完成标书并保存为可编辑文档",
        "校验章节齐全后渲染自包含标书 HTML，保存为可编辑产出物并生成评分覆盖、评分索引、风险提示与资格自查审校块。",
        "内容与演示",
        icon="📄",
    ),
    _base(
        "bid_save",
        "保存标书修订版本",
        "按用户批注改写完整标书 HTML 后，为原产出物追加一个新版本。",
        "内容与演示",
        icon="💾",
    ),
    _base(
        "image_extract_facts",
        "图片事实提取",
        "通过受管的视觉服务从图片中提取事实信息。",
        "视觉与媒体",
        icon="🖼️",
    ),
    _base(
        "generate_images",
        "生成图片",
        "按图片规格生成并持久化真实图片资产，使用管理员配置的图片模型。",
        "视觉与媒体",
        icon="🎨",
        config_url="/models",
        config_kind="models",
    ),
    _base(
        "presentation_create",
        "生成 PPT",
        "按业务简报生成完整演示文稿，并返回可交付的 PPT 产物。",
        "内容与演示",
        icon="📽️",
        config_url="/settings/presentation",
        config_kind="presentation",
    ),
    _base(
        "content_production",
        "内容生产",
        "受管的长文生产流水线（结构、风格、配图、校验与组装）。",
        "内容与演示",
        icon="📰",
    ),
    _base(
        "run_script",
        "代码执行（沙箱）",
        "在受管执行环境中运行普通 Python 或 Skill 插件脚本。",
        "执行沙箱",
        icon="⚙️",
        config_url="/settings/sandbox",
        config_kind="sandbox",
    ),
    _base(
        "skillhub_install",
        "安装 SkillHub Skill",
        "从 SkillHub 安装指定 Skill 到当前用户的个人技能库。",
        "技能与扩展",
        icon="🧩",
    ),
    _base(
        "call_business_agent",
        "调用业务子 Agent",
        "把子任务委派给已绑定的业务子 Agent，并拿回它的最终答复。",
        "交互与编排",
        icon="🤝",
    ),
)

BASE_TOOL_NAMES = tuple(item["key"] for item in BASE_TOOL_META)

# Chinese labels/descriptions for plugin tools seen in the bundled plugins. Any
# other installed plugin tool falls back to "<plugin> 提供的工具 <tool>".
PLUGIN_TOOL_META: dict[str, dict[str, str]] = {
    "a2ui": {"label": "A2UI 交互界面", "description": "把结构化数据渲染成可交互的 A2UI 界面。", "icon": "🧩"},
    "a2ui_catalog": {"label": "A2UI 组件目录", "description": "查看可用的 A2UI 组件及其数据结构。", "icon": "🗂️"},
    "poster_generate": {"label": "生成海报", "description": "按海报需求生成海报图片产物。", "icon": "🖼️"},
    "roadbook_generate": {"label": "生成路书", "description": "按路书模板与行程需求生成可编辑 HTML 路书。", "icon": "🗺️"},
    "poster_open_form": {"label": "打开海报表单", "description": "打开海报需求采集表单。", "icon": "📝"},
    "poster_parse": {"label": "解析海报需求", "description": "解析海报需求文本，提取可用的设计要素。", "icon": "🔍"},
    "travel_plan_form": {"label": "打开行程表单", "description": "打开行程/路书需求采集表单。", "icon": "🧳"},
    "travel_save_roadbook": {"label": "保存行程路书", "description": "把规划好的行程保存为路书。", "icon": "🗺️"},
    "travel_search": {"label": "行程搜索", "description": "检索行程相关的目的地、交通或住宿信息。", "icon": "✈️"},
    "file_export": {"label": "导出文件", "description": "把生成的文件导出为可下载的交付物。", "icon": "📤"},
    "file_read": {"label": "读取导出文件", "description": "读取已导出文件的内容。", "icon": "📖"},
    "notify_send": {"label": "发送通知", "description": "向用户或会话发送通知消息。", "icon": "🔔"},
    "ocr_image": {"label": "图片文字识别", "description": "识别图片中的文字（OCR）。", "icon": "🔤"},
    "web_extract": {"label": "网页正文提取", "description": "抓取网页并提取正文内容。", "icon": "🌐"},
}


def compiled_http_tool_name(tool_id: str, name: Any) -> str:
    """Reproduce chat-api's ``ToolProfileCompiler._name("http", ...)``."""
    label = str(name or "tool")
    safe = re.sub(r"[^a-zA-Z0-9_]+", "_", label).strip("_").lower() or "tool"
    digest = hashlib.sha256(f"http:{tool_id}:{label}".encode()).hexdigest()[:10]
    return f"askai_http_{safe[:80]}_{digest}"


def compiled_mcp_tool_names(tool_id: str, discovered_tools: Any) -> list[str]:
    """Reproduce the compiled names for an MCP row's discovered tools."""
    names: list[str] = []
    if not isinstance(discovered_tools, list):
        return names
    for item in discovered_tools:
        if not isinstance(item, dict):
            continue
        native_name = str(item.get("name") or "").strip()
        if not native_name:
            continue
        safe = re.sub(r"[^a-zA-Z0-9_]+", "_", native_name).strip("_").lower() or "tool"
        digest = hashlib.sha256(f"mcp:{tool_id}:{native_name}".encode()).hexdigest()[:10]
        names.append(f"askai_mcp_{safe[:80]}_{digest}")
    return names


def _safe_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


async def _base_items(main_id: str) -> list[dict[str, Any]]:
    disabled: set[str] = set()
    cursor = get_db()[TOOL_CONTROLS].find(
        {"main_id": main_id, "enabled": False}, {"key": 1}
    )
    async for row in cursor:
        key = str(row.get("key") or "").strip()
        if key:
            disabled.add(key)
    items: list[dict[str, Any]] = []
    for meta in BASE_TOOL_META:
        item = {**meta, "enabled": meta["key"] not in disabled}
        items.append(item)
    return items


async def _plugin_items(main_id: str) -> list[dict[str, Any]]:
    cursor = get_db()[PLUGINS].find(
        {"main_id": main_id, "engine": "dsh"},
        {
            "_id": 1,
            "name": 1,
            "version": 1,
            "enabled": 1,
            "tool_names": 1,
            "owner_user_id": 1,
            "availability.status": 1,
        },
    )
    items: list[dict[str, Any]] = []
    async for row in cursor:
        # Organization plugins only; personal installs are per-user and are not
        # part of the tenant tool catalog.
        if str(row.get("owner_user_id") or "").strip():
            continue
        plugin_name = str(row.get("name") or "").strip()
        if not plugin_name:
            continue
        installation_id = str(row.get("_id") or "")
        plugin_enabled = bool(row.get("enabled"))
        availability = str((row.get("availability") or {}).get("status") or "unverified")
        usable = plugin_enabled and availability in PLUGIN_USABLE_AVAILABILITY
        tools = row.get("tool_names") or []
        if not isinstance(tools, list):
            continue
        for raw_tool in tools:
            tool = str(raw_tool or "").strip()
            if not tool:
                continue
            meta = PLUGIN_TOOL_META.get(tool) or {
                "label": tool,
                "description": f"插件 {plugin_name} 提供的工具 {tool}。",
                "icon": "🔌",
            }
            items.append(
                {
                    "key": f"{plugin_name}:{tool}",
                    "name": meta["label"],
                    "label": meta["label"],
                    "displayName": meta["label"],
                    "businessGroup": "",
                    "description": meta["description"],
                    "category": "插件工具",
                    "layer": "plugin",
                    "source": f"plugin:{plugin_name}",
                    "enabled": usable,
                    "deletable": False,
                    "toggleable": False,
                    "configurable": True,
                    "configUrl": "/dsh-plugins",
                    "configKind": "plugin",
                    "controlName": None,
                    "allowlistName": None,
                    "compiledName": tool,
                    "compiledNames": [tool],
                    "icon": meta.get("icon") or "🔌",
                    "pluginId": installation_id,
                    "pluginName": plugin_name,
                    "pluginVersion": str(row.get("version") or ""),
                    "pluginEnabled": plugin_enabled,
                    "availability": availability,
                }
            )
    items.sort(key=lambda item: (item["pluginName"], item["compiledName"] or ""))
    return items


async def _business_items(main_id: str) -> list[dict[str, Any]]:
    cursor = get_db()[EXTERNAL_TOOLS].find(
        organization_tool_query(main_id),
        {
            "_id": 1,
            "name": 1,
            "display_name": 1,
            "business_group": 1,
            "type": 1,
            "status": 1,
            "description": 1,
            "usage_hint": 1,
            "discovered_tools": 1,
            "updated_at": 1,
        },
    ).sort("name", 1)
    items: list[dict[str, Any]] = []
    async for row in cursor:
        tool_id = str(row.get("_id") or "")
        if not tool_id:
            continue
        tool_type = str(row.get("type") or "http").strip().lower()
        name = str(row.get("name") or "").strip() or tool_id
        display_name = str(row.get("display_name") or "").strip()
        business_group = str(row.get("business_group") or "").strip()
        compiled_names: list[str]
        if tool_type == "mcp":
            compiled_names = compiled_mcp_tool_names(tool_id, row.get("discovered_tools"))
        else:
            compiled_names = [compiled_http_tool_name(tool_id, name)]
        compiled_name = compiled_names[0] if len(compiled_names) == 1 else None
        description = str(row.get("description") or row.get("usage_hint") or name)
        items.append(
            {
                "key": f"tool:{tool_id}",
                "name": name,
                "label": display_name or name,
                "displayName": display_name,
                "businessGroup": business_group,
                "description": description,
                "category": business_group or "业务工具",
                "layer": "business",
                "source": "external",
                "enabled": str(row.get("status") or "disabled") == "active",
                "deletable": True,
                "toggleable": True,
                "configurable": True,
                "configUrl": f"/tools/{tool_id}/edit",
                "configKind": "external-tool",
                "controlName": None,
                "allowlistName": compiled_name,
                "compiledName": compiled_name,
                "compiledNames": compiled_names,
                "icon": "🧰",
                "toolId": tool_id,
                "toolType": tool_type,
            }
        )
    return items


async def build_tool_catalog(main_id: str) -> dict[str, Any]:
    """Return the full catalog for one tenant: ``{items, categories, summary}``."""
    main_id = str(main_id or "default")
    items = [*await _base_items(main_id), *await _plugin_items(main_id), *await _business_items(main_id)]
    # Base categories keep their declared order; business-group names come after
    # them (first appearance in the name-sorted business items), deduplicated.
    categories = list(CATEGORIES)
    business_groups: list[str] = []
    for item in items:
        category = str(item.get("category") or "").strip()
        if item.get("layer") == "business" and item.get("businessGroup"):
            group = str(item.get("businessGroup")).strip()
            if group and group not in business_groups:
                business_groups.append(group)
        if category and category not in categories:
            categories.append(category)
    summary = {
        "total": len(items),
        "base": sum(1 for item in items if item["layer"] == "base"),
        "plugin": sum(1 for item in items if item["layer"] == "plugin"),
        "business": sum(1 for item in items if item["layer"] == "business"),
        "enabled": sum(1 for item in items if item["enabled"]),
        "businessGroups": business_groups,
    }
    return {"items": items, "categories": categories, "summary": summary}


def find_catalog_item(catalog: dict[str, Any], key: str) -> dict[str, Any] | None:
    key = str(key or "")
    return next((item for item in catalog.get("items", []) if item.get("key") == key), None)


async def set_base_tool_enabled(main_id: str, control_name: str, enabled: bool, username: str) -> None:
    """Upsert the tenant's ``tool_controls`` switch for one base tool."""
    from datetime import datetime, timezone

    await ensure_indexes()
    now = datetime.now(timezone.utc)
    await get_db()[TOOL_CONTROLS].update_one(
        {"main_id": main_id, "key": control_name},
        {
            "$set": {
                "main_id": main_id,
                "key": control_name,
                "enabled": bool(enabled),
                "updated_at": now,
                "updated_by": str(username or ""),
            }
        },
        upsert=True,
    )


_index_ready = False


async def ensure_indexes() -> None:
    global _index_ready
    if _index_ready:
        return
    db = get_db()
    try:
        await db[TOOL_CONTROLS].create_index(
            [("main_id", 1), ("key", 1)], unique=True, name="tool_controls_main_key"
        )
    except Exception:  # pragma: no cover - index creation is best-effort
        pass
    _index_ready = True
