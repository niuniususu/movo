"""Poster capability package: streamed poster generation backed by the configured image model."""
from .service import POSTER_TEMPLATES, poster_generate, poster_generate_input_schema

__all__ = ["POSTER_TEMPLATES", "poster_generate", "poster_generate_input_schema"]
