"""Generic visual-design Agent package: category presets, Briefs, confirmation and generation."""
from .presets import category_presets, get_category, get_template, list_templates, style_presets
from .service import (
    image_design_generate,
    image_design_generate_input_schema,
    image_design_prepare,
    image_design_prepare_input_schema,
)

__all__ = [
    "category_presets",
    "style_presets",
    "get_category",
    "get_template",
    "list_templates",
    "image_design_prepare",
    "image_design_generate",
    "image_design_prepare_input_schema",
    "image_design_generate_input_schema",
]
