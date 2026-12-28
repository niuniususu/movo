"""Select and run a document parser backend, with an explicit Docling fallback."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.services.document_parsing_service import ParsedDocument

logger = logging.getLogger(__name__)


def _parser_plan(config: dict[str, Any], override: str) -> list[str]:
    requested = (override or "").strip().lower()
    provider = requested if requested and requested != "auto" else str(config.get("provider") or "docling").strip().lower()
    fallback = bool(config.get("fallbackEnabled", True))
    if provider == "auto":
        plan: list[str] = []
        self_hosted = config.get("mineruSelfHosted") if isinstance(config.get("mineruSelfHosted"), dict) else {}
        cloud = config.get("mineruApi") if isinstance(config.get("mineruApi"), dict) else {}
        if self_hosted.get("enabled"):
            plan.append("mineru_self_hosted")
        if cloud.get("enabled"):
            plan.append("mineru_api")
        plan.append("docling")
        return list(dict.fromkeys(plan))
    plan = [provider]
    if provider not in {"docling", "mineru_api", "mineru_self_hosted"}:
        raise RuntimeError(f"unknown document parser provider: {provider}")
    if provider != "docling" and fallback:
        plan.append("docling")
    return plan


def parse_document(
    path: Path,
    filename: str,
    *,
    main_id: str = "default",
    parser_override: str = "",
    parsing_settings: dict[str, Any] | None = None,
    chunk_size: int = 1500,
    chunk_overlap: int = 80,
) -> "ParsedDocument":
    """Dispatch to the configured parsing backend, with an explicit Docling fallback."""
    from app.services.document_parsing_service import parse_document_docling
    from app.services.parser_settings import resolve_parsing_settings

    config = parsing_settings if isinstance(parsing_settings, dict) else resolve_parsing_settings(main_id)
    plan = _parser_plan(config, parser_override)
    errors: list[str] = []
    for candidate in plan:
        try:
            if candidate == "docling":
                parsed = parse_document_docling(path, filename)
                if errors:
                    parsed.raw["parserFallback"] = {
                        "used": True, "primary": plan[0], "primaryError": errors[0][:300], "errors": errors[:3],
                    }
                return parsed
            section = config.get("mineruApi" if candidate == "mineru_api" else "mineruSelfHosted")
            section = dict(section) if isinstance(section, dict) else {}
            from app.services.mineru_parser import parse_with_mineru

            return parse_with_mineru(
                path, filename, provider=candidate, config=section,
                chunk_size=chunk_size, chunk_overlap=chunk_overlap,
            )
        except Exception as exc:  # noqa: BLE001 - fallback is explicit and recorded
            errors.append(f"{candidate}: {type(exc).__name__}: {str(exc)[:200]}")
            logger.warning("document parser %s failed for %s: %s", candidate, filename, str(exc)[:300])
    raise RuntimeError("all document parsers failed: " + "; ".join(errors))
