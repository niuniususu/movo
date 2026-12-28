# Image design package

A reusable visual-design layer for any MOVO business agent. Travel posters are the first adapter; tech, food and social marketing use the same flow.

## Flow

1. `image_design_prepare` (`image_design.prepare@v1`) collects a Brief from any mix of user request, direct category fields, an uploaded document and reference images.
2. The Brief is saved as a pending standard `config-drawer` with compatible visual styles, category-specific confirmation fields, ratio/resolution/count and provenance.
3. The user edits/confirms the drawer. `image_design_generate` (`image_design.generate@v1`) accepts only that submitted owned drawer, never unconfirmed arguments.
4. The shared generation engine builds the category prompt, streams an `image` block, retries transient failures and registers AssetHub deliverables.

## Modules

- `presets.py`: category fields + reusable visual styles (data only; safe for any agent to import).
- `brief.py`: field/option normalization, explicit-over-derived merge, drawer step builder.
- `prompts.py`: one prompt composer for all categories.
- `extract.py`: structured chat-LLM and vision extraction contracts.
- `sources.py`: owner-scoped document/image upload resolution and parse wait.
- `engine.py`: business-agnostic progress/retry/AssetHub generation loop.
- `service.py`: the two capability handlers and public schemas.

## Direct reuse

```python
from app.enterprise_capabilities.image_design import (
    category_presets, style_presets, get_category, get_template, list_templates,
)
```

A custom business agent can render its own UI using `brief.drawer_steps(...)` / `brief.brief_snapshot(...)` and call the shared `engine.run_design_generation(DesignGenerationPlan(...), context, ...)`. It should not copy prompt or AssetHub registration code.

## Precedence and honesty

- Explicit user fields override text/document/image extraction; an explicit empty value clears a derived field.
- Missing required fields are reported in the drawer and generation refuses until filled.
- If no chat/vision model is available, prepare still opens the manual confirmation drawer with an explicit warning; it never invents extracted facts. Unreadable uploaded sources return a concrete error.
- Reference-image analysis is instructed to extract style direction and only clearly legible reusable copy, never logos, watermarks or QR content.
- Style previews in `apps/user-web/public/poster-templates/` are original SVG schematics; no third-party artwork is bundled.

## Extending

Add a style to `_STYLE_PRESETS` with its `compatibleCategories`, `recommendedFor`, preview URL and visual fields, or add a category preset with fields and guidance. No generation or UI protocol change is required.
