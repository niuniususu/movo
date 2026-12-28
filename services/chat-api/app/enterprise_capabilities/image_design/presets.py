"""Shared image-design presets: business categories, confirmation fields, and visual styles.

This module is deliberately UI- and model-agnostic. Business agents may read the
catalogue to build their own flow, or let the generic image_design capability
render the standard confirmation drawer. Travel posters are one category/style
combination in this registry, not a separate template system.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

# (ratio, resolution) -> real image-model size. Verified accepted by gpt-image-2.
RATIO_SIZES: dict[str, dict[str, str]] = {
    "3:4": {"1k": "1152x1536", "2k": "1536x2048"},
    "1:1": {"1k": "1024x1024", "2k": "2048x2048"},
    "4:3": {"1k": "1536x1152", "2k": "2048x1536"},
}
RATIO_LABELS = {"3:4": "竖版 3:4", "1:1": "方图 1:1", "4:3": "横版 4:3"}
RESOLUTION_LABELS = {"1k": "标准 1K", "2k": "高清 2K"}

DEFAULT_OPTIONS = {"ratio": "3:4", "resolution": "1k", "count": 1}


def _field(
    name: str,
    label: str,
    *,
    type: str = "text",
    required: bool = False,
    placeholder: str = "",
    promptLabel: str = "",
    maxChars: int = 120,
) -> dict[str, Any]:
    return {
        "name": name,
        "label": label,
        "type": type,
        "required": required,
        "placeholder": placeholder,
        "promptLabel": promptLabel or label,
        "maxChars": maxChars,
    }


_CATEGORY_PRESETS: list[dict[str, Any]] = [
    {
        "id": "travel",
        "name": "旅游出行",
        "description": "面向旅行社、目的地、酒店与文旅活动，把线路、亮点和出发理由做成可传播的旅行海报。",
        "example": "云南 5 天 4 晚慢游线路",
        "aliases": ["旅游", "旅行", "文旅", "线路", "景点", " itinerary", "travel", "trip", "tour"],
        "role": "资深旅行社视觉设计师",
        "artifactNoun": "旅行海报",
        "defaultTitle": "精选旅行线路",
        "defaultStyleId": "tpl-aurora",
        "recommendedStyleIds": ["tpl-aurora"],
        "promptGuidance": "用与目的地气质相符的真实摄影感风景或精致插画作为主视觉，留出干净的文案区，整体像专业旅行社成品海报。",
        "fields": [
            _field("title", "主标题", required=True, placeholder="例如：云南大理丽江 5 天 4 晚慢游之旅", promptLabel="主标题", maxChars=80),
            _field("subtitle", "副标题", placeholder="一句话补充气质或卖点", promptLabel="副标题", maxChars=120),
            _field("destination", "目的地", placeholder="例如：云南 · 大理 · 丽江", promptLabel="目的地", maxChars=80),
            _field("date", "出行日期", placeholder="例如：2027-03-18 或 春季", promptLabel="出行日期", maxChars=60),
            _field("days", "行程天数", type="number", placeholder="例如：5", promptLabel="行程天数", maxChars=8),
            _field("price", "参考价格", placeholder="例如：¥3,680 起 / 人", promptLabel="参考价格", maxChars=60),
            _field("highlights", "景点与行程亮点（每行一条）", type="textarea", required=True, placeholder="每行一个景点或体验，例如：洱海骑行\n玉龙雪山", promptLabel="行程亮点（逐条列出，用圆点或序号）", maxChars=480),
            _field("audience", "适合人群", placeholder="例如：情侣、朋友与亲子家庭", promptLabel="适合人群", maxChars=60),
        ],
    },
    {
        "id": "tech",
        "name": "科技产品",
        "description": "面向新品发布、产品功能、SaaS 与科技活动，把复杂卖点压缩成一张可读的发布海报。",
        "example": "AI 眼镜新品发布",
        "aliases": ["科技", "产品发布", "新品发布", "互联网", "AI", "SaaS", "硬件", "tech", "product", "launch"],
        "role": "资深科技品牌视觉设计师",
        "artifactNoun": "科技产品发布海报",
        "defaultTitle": "新品发布",
        "defaultStyleId": "tpl-neon-grid",
        "recommendedStyleIds": ["tpl-neon-grid"],
        "promptGuidance": "以产品主体、关键界面或克制的抽象科技场景作为主视觉，突出一个核心能力；不要编造参数、认证、价格或发布日期。",
        "fields": [
            _field("title", "主标题", required=True, placeholder="例如：新一代 AI 眼镜，正式发布", promptLabel="主标题", maxChars=80),
            _field("subtitle", "副标题", placeholder="一句话价值主张", promptLabel="副标题", maxChars=120),
            _field("product", "产品名称", required=True, placeholder="例如：Light AI 眼镜", promptLabel="产品名称", maxChars=80),
            _field("features", "核心卖点（每行一条）", type="textarea", required=True, placeholder="每行一个已验证卖点，例如：实时翻译\n全天续航", promptLabel="核心卖点（逐条列出，用圆点或序号）", maxChars=480),
            _field("launchDate", "发布节点", placeholder="例如：2027 春季发布会 / 今日开售", promptLabel="发布节点", maxChars=60),
            _field("price", "价格 / 预约权益", placeholder="例如：首发价 ¥1,999 起", promptLabel="价格 / 预约权益", maxChars=60),
            _field("audience", "目标人群", placeholder="例如：创作者与移动办公人群", promptLabel="目标人群", maxChars=60),
            _field("cta", "行动号召", placeholder="例如：立即预约 / 预约体验", promptLabel="行动号召", maxChars=80),
            _field("brand", "品牌名", placeholder="例如：LightLab", promptLabel="品牌名", maxChars=60),
        ],
    },
    {
        "id": "food",
        "name": "餐饮美食",
        "description": "面向餐厅、茶饮、烘焙与外卖活动，把招牌菜品、口味和优惠做成有食欲的海报。",
        "example": "秋日限定桂花拿铁",
        "aliases": ["餐饮", "美食", "餐厅", "火锅", "烧烤", "小吃", "饮品", "茶饮", "奶茶", "咖啡", "甜品", "蛋糕", "烘焙", "外卖", "菜品", "饭店", "食堂", "food", "restaurant", "menu", "cafe"],
        "role": "资深餐饮品牌视觉设计师",
        "artifactNoun": "餐饮美食海报",
        "defaultTitle": "今日招牌",
        "defaultStyleId": "tpl-feast",
        "recommendedStyleIds": ["tpl-feast"],
        "promptGuidance": "以有食欲的菜品近景、食材质感与热气作为主视觉；菜品、价格与优惠必须来自已提供文案，不要编造菜品或折扣。",
        "fields": [
            _field("title", "主标题", required=True, placeholder="例如：秋日限定 · 桂花拿铁", promptLabel="主标题", maxChars=80),
            _field("subtitle", "副标题", placeholder="一句话口味或氛围", promptLabel="副标题", maxChars=120),
            _field("dishes", "招牌菜品（每行一道）", type="textarea", required=True, placeholder="每行一道菜，可带一句描述，例如：酸菜鱼 · 现杀鲜鱼", promptLabel="招牌菜品（逐条列出，可带一句描述）", maxChars=480),
            _field("taste", "口味 / 食材特色", placeholder="例如：桂花清香 · 鲜奶现萃", promptLabel="口味 / 食材特色", maxChars=120),
            _field("price", "价格 / 套餐", placeholder="例如：双人套餐 ¥128", promptLabel="价格 / 套餐", maxChars=60),
            _field("store", "门店 / 地址", placeholder="例如：XX 路 88 号 · 一楼", promptLabel="门店 / 地址", maxChars=80),
            _field("promotion", "活动优惠", placeholder="例如：10 月 1 日至 7 日，第二杯半价", promptLabel="活动优惠", maxChars=120),
            _field("cta", "行动号召", placeholder="例如：到店尝鲜 / 立即下单", promptLabel="行动号召", maxChars=80),
        ],
    },
    {
        "id": "social",
        "name": "社媒营销",
        "description": "面向小红书、抖音、朋友圈与电商种草，把卖点、受众和行动号召做成手机第一眼可读的社媒海报。",
        "example": "露营椅新品种草",
        "aliases": ["社媒", "社交媒体", "小红书", "抖音", "朋友圈", "种草", "电商", "social", "social media", "xhs", "instagram"],
        "role": "资深社交媒体视觉设计师",
        "artifactNoun": "社媒营销海报",
        "defaultTitle": "限时上新",
        "defaultStyleId": "tpl-xiaohongshu",
        "recommendedStyleIds": ["tpl-xiaohongshu", "tpl-douyin", "tpl-social-pop"],
        "promptGuidance": "以移动端信息流第一眼可读为优先，只突出一个核心卖点和行动号召；不要编造福利、销量、评价、二维码或联系方式。",
        "fields": [
            _field("title", "主标题", required=True, placeholder="例如：一张椅子，把周末搬进山野", promptLabel="主标题", maxChars=80),
            _field("subtitle", "副标题", placeholder="补一句使用场景或情绪", promptLabel="副标题", maxChars=120),
            _field("product", "推广产品 / 主题", required=True, placeholder="例如：轻量折叠露营椅", promptLabel="推广产品 / 主题", maxChars=80),
            _field("sellingPoints", "核心卖点（每行一条）", type="textarea", required=True, placeholder="每行一个卖点，例如：一键折叠\n承重 120kg", promptLabel="核心卖点（逐条列出，用圆点或序号）", maxChars=480),
            _field("audience", "目标受众", placeholder="例如：周末露营与自驾人群", promptLabel="目标受众", maxChars=60),
            _field("offer", "福利 / 价格", placeholder="例如：新品立减 ¥30", promptLabel="福利 / 价格", maxChars=100),
            _field("cta", "行动号召", placeholder="例如：点击小红书店铺入手", promptLabel="行动号召", maxChars=80),
            _field("brand", "账号 / 品牌", placeholder="例如：@山野研究所", promptLabel="账号 / 品牌", maxChars=60),
            _field("hashtags", "话题标签", placeholder="例如：#周末露营 #轻量装备", promptLabel="话题标签", maxChars=120),
        ],
    },
]

# Visual styles are independent of categories: category decides WHAT to say,
# style decides HOW it looks. compatibleCategories narrows the gallery to
# sensible combinations without hard-coupling one style to one business.
_STYLE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "tpl-aurora",
        "name": "星云极光",
        "mood": "科技 · 现代 · 夜间出发",
        "description": "深蓝到紫罗兰的渐变夜空、极光光晕与细星点，大字标题醒目，适合高端线路与新品发布。",
        "palette": "deep navy to violet gradient with aurora glow, subtle stars, luminous typography",
        "composition": "luminous central hero, bold headline with generous sky space, clean information capsule near the bottom",
        "typography": "large confident sans-serif headline, thin airy labels, luminous high-contrast text",
        "compatibleCategories": ["travel", "tech", "social"],
        "recommendedFor": ["travel"],
        "previewUrl": "/poster-templates/tpl-aurora.svg",
        "legacyRecommended": True,
    },
    {
        "id": "tpl-editorial",
        "name": "白纸编辑",
        "mood": "极简 · 杂志 · 文艺慢游",
        "description": "米白纸感、克制的衬线大标题与充足留白，像旅行杂志封面，适合深度慢游与人文线路。",
        "palette": "warm off-white paper, editorial serif headline, generous whitespace, muted sage accent",
        "composition": "magazine-cover grid with one quiet hero image, large serif headline, fine rules and small caption details",
        "typography": "elegant serif display headline with restrained sans-serif body copy and wide letter spacing",
        "compatibleCategories": ["travel", "tech", "food", "social"],
        "recommendedFor": [],
        "previewUrl": "/poster-templates/tpl-editorial.svg",
        "legacyRecommended": False,
    },
    {
        "id": "tpl-festival",
        "name": "暖阳市集",
        "mood": "活泼 · 节庆 · 亲子",
        "description": "橙黄暖色、圆形几何装饰与手写感动感笔触，适合亲子、节庆与限时优惠活动。",
        "palette": "warm orange and sunny yellow, rounded geometric shapes, playful hand-lettered accents",
        "composition": "playful circular badges and confetti shapes around a friendly center hero, high-energy diagonal grouping",
        "typography": "chunky rounded display type, handwritten accent strokes, large friendly numerals",
        "compatibleCategories": ["travel", "food", "social"],
        "recommendedFor": [],
        "previewUrl": "/poster-templates/tpl-festival.svg",
        "legacyRecommended": False,
    },
    {
        "id": "tpl-neon-grid",
        "name": "霓虹矩阵",
        "mood": "科技 · 未来 · 数字发布",
        "description": "深墨底色上的霓虹青与电光紫栅格、玻璃拟态信息面板、粗体无衬线大标题，适合新品发布、AI 产品与科技活动。",
        "palette": "near-black ink background, cyan and electric violet neon grid, glassmorphism panels, sharp luminous sans-serif type",
        "composition": "central hero or abstract data grid, headline in the upper third, one feature stack, generous dark negative space and crisp alignment",
        "typography": "oversized bold geometric sans-serif headline with compact uppercase labels and luminous high contrast",
        "compatibleCategories": ["tech", "social", "travel"],
        "recommendedFor": ["tech"],
        "previewUrl": "/poster-templates/tpl-neon-grid.svg",
        "legacyRecommended": False,
    },
    {
        "id": "tpl-feast",
        "name": "烟火餐桌",
        "mood": "餐饮 · 暖调 · 食欲感",
        "description": "暖红与琥珀色餐桌光、菜品近景、手写感菜单标注和圆形优惠贴纸，适合餐厅招牌菜、套餐与节庆活动。",
        "palette": "warm terracotta red, amber candlelight, appetizing natural food colors, cream paper accent",
        "composition": "dish close-up as the hero in the lower two-thirds, round badge or price sticker, brush-marker highlight, menu-like side notes",
        "typography": "bold rounded Chinese display headline with handwritten menu accents and clear numeric badges",
        "compatibleCategories": ["food", "social"],
        "recommendedFor": ["food"],
        "previewUrl": "/poster-templates/tpl-feast.svg",
        "legacyRecommended": False,
    },
    {
        "id": "tpl-social-pop",
        "name": "社媒爆点",
        "mood": "社媒 · 波普 · 高对比",
        "description": "高饱和撞色块、夸张描边大字、贴纸式标签与明确行动号召，专为手机信息流第一眼识别设计。",
        "palette": "high-saturation electric yellow, hot pink and cobalt blue color blocks, thick black outlines, white sticker labels",
        "composition": "one dominant typographic hook, product or benefit cutout, oversized CTA sticker, mobile-first center-safe layout",
        "typography": "extra-bold poster sans with sticker-outlined text and short punchy lines",
        "compatibleCategories": ["social", "food", "tech"],
        "recommendedFor": ["social"],
        "previewUrl": "/poster-templates/tpl-social-pop.svg",
        "legacyRecommended": False,
    },
    {
        "id": "tpl-xiaohongshu",
        "name": "小红书笔记封面",
        "mood": "小红书 · 种草笔记 · 奶油手账",
        "description": "奶油米色纸感底、蜜桃粉与珊瑚橙点缀，手写感下划线、圆角贴纸标签和清晰的两行大标题，像一篇高收藏的种草笔记封面。",
        "palette": "creamy beige paper background, soft peach pink and coral accents, warm sunlight, hand-drawn underline and highlight strokes, sticker labels",
        "composition": "3:4 mobile cover: big bold two-line title in the upper third, product or scene photo in a rounded paper-cutout frame in the center, 2-3 circled key-benefit stickers around it, small brand/hashtag footer",
        "typography": "chunky rounded Chinese display headline with marker highlight, small friendly handwritten labels, high legibility on phone screens",
        "compatibleCategories": ["social", "food", "travel"],
        "recommendedFor": ["social"],
        "previewUrl": "/poster-templates/tpl-xiaohongshu.svg",
        "legacyRecommended": False,
    },
    {
        "id": "tpl-douyin",
        "name": "抖音吸睛封面",
        "mood": "抖音 · 强冲击 · 大字封面",
        "description": "高对比深色背景配荧光黄与青色强调，超粗描边大字与斜向动感条纹，适合抖音竖屏视频封面第一眼抓住注意力。",
        "palette": "near-black high-contrast background, neon yellow and electric cyan accents, diagonal energetic stripes, thick black-outlined white headline",
        "composition": "vertical cover safe in the center: oversized hook headline in the upper half, subject close-up in the lower half, one bold badge sticker, clean edges for the profile/UI overlay",
        "typography": "extra-heavy condensed sans headline with thick outline, short punchy lines, oversized numerals and exclamation badge",
        "compatibleCategories": ["social", "food", "tech", "travel"],
        "recommendedFor": ["social"],
        "previewUrl": "/poster-templates/tpl-douyin.svg",
        "legacyRecommended": False,
    },
]


def _normalize_key(value: Any) -> str:
    return str(value or "").strip().lower()


def category_presets() -> list[dict[str, Any]]:
    """Return a deep copy safe for a caller to annotate."""
    return deepcopy(_CATEGORY_PRESETS)


def style_presets() -> list[dict[str, Any]]:
    return deepcopy(_STYLE_PRESETS)


def get_category(value: Any) -> dict[str, Any] | None:
    """Resolve a category id, name, or alias (case-insensitive)."""
    key = _normalize_key(value)
    if not key:
        return None
    for item in _CATEGORY_PRESETS:
        names = [item["id"], item["name"], *item.get("aliases", [])]
        if any(key == _normalize_key(name) for name in names):
            return deepcopy(item)
    return None


def get_template(value: Any) -> dict[str, Any] | None:
    """Resolve a style/template id or display name."""
    key = _normalize_key(value)
    if not key:
        return None
    for item in _STYLE_PRESETS:
        if key in (_normalize_key(item["id"]), _normalize_key(item["name"])):
            return deepcopy(item)
    return None


def template_compatible(template: dict[str, Any] | None, category_id: str) -> bool:
    if not isinstance(template, dict):
        return False
    return category_id in (template.get("compatibleCategories") or [])


def template_strict(category: dict[str, Any], value: Any) -> dict[str, Any] | None:
    """Resolve a style only when it is compatible with this business category."""
    template = get_template(value)
    if not template or not template_compatible(template, str(category.get("id") or "")):
        return None
    return template


def recommended_template_id(category: dict[str, Any]) -> str:
    for candidate in category.get("recommendedStyleIds") or []:
        template = get_template(candidate)
        if template_compatible(template, str(category.get("id") or "")):
            return str(template["id"])
    default = get_template(category.get("defaultStyleId"))
    if template_compatible(default, str(category.get("id") or "")):
        return str(default["id"])
    for item in _STYLE_PRESETS:
        if template_compatible(item, str(category.get("id") or "")):
            return str(item["id"])
    return ""


def list_templates(category_id: str | None = None) -> list[dict[str, Any]]:
    """List compatible styles, default recommendation first."""
    if not category_id:
        return deepcopy(_STYLE_PRESETS)
    recommended = str(recommended_template_id(get_category(category_id) or {"id": ""}))
    items = [deepcopy(item) for item in _STYLE_PRESETS if template_compatible(item, category_id)]
    items.sort(key=lambda item: 0 if item["id"] == recommended else 1)
    return items


def legacy_poster_templates() -> list[dict[str, Any]]:
    """The original three travel poster templates, with the old fields intact."""
    out: list[dict[str, Any]] = []
    for item in _STYLE_PRESETS:
        if item["id"] not in ("tpl-aurora", "tpl-editorial", "tpl-festival"):
            continue
        legacy = deepcopy(item)
        legacy["recommended"] = bool(item.get("legacyRecommended"))
        out.append(legacy)
    return out


def field_names(category: dict[str, Any]) -> list[str]:
    return [str(item.get("name") or "") for item in category.get("fields") or []]


def field_spec(category: dict[str, Any], name: str) -> dict[str, Any] | None:
    for item in category.get("fields") or []:
        if item.get("name") == name:
            return deepcopy(item)
    return None


def required_fields(category: dict[str, Any]) -> list[str]:
    return [str(item["name"]) for item in category.get("fields") or [] if item.get("required")]


def category_prompt_text() -> str:
    """Compact catalogue for the Brief-extraction prompt."""
    parts: list[str] = []
    for item in _CATEGORY_PRESETS:
        fields = "; ".join(
            f"{field['name']} ({field.get('promptLabel') or field.get('label')})"
            + (" [required]" if field.get("required") else "")
            for field in item.get("fields") or []
        )
        parts.append(f"- {item['id']} = {item['name']}: {fields}")
    return "\n".join(parts)


def style_prompt_text() -> str:
    return "\n".join(f"- {item['id']} = {item['name']} ({item['mood']})" for item in _STYLE_PRESETS)
