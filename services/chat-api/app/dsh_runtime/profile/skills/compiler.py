"""Compile authorized ASKAI Skill rows into one immutable DSH Skill Profile."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

from app.dsh_runtime.profile.tools import ToolProfileDefinition
from app.enterprise_capabilities.content.styles import is_writing_style

from .catalog import SkillCatalog
from .models import CompiledSkillProfile, DshSkillDefinition, WritingStyleDefinition
from .workflow import compile_workflow_body, workflow_nodes
from .execution_access import skill_execution_is_allowed


logger = logging.getLogger(__name__)


class SkillProfileCompiler:
    def __init__(self, catalog: SkillCatalog) -> None:
        self._catalog = catalog

    async def compile(
        self, *, tenant_id: str, user_id: str, tools: tuple[ToolProfileDefinition, ...],
        agent: dict[str, Any] | None = None,
    ) -> CompiledSkillProfile:
        rows = await self._catalog.list_enabled(tenant_id, user_id)
        if agent is not None:
            rows = await self._apply_agent_skill_policy(tenant_id, rows, agent)
        styles = tuple(self._compile_style(row) for row in rows if is_writing_style(row))
        style_refs = self._style_ref_aliases(styles)
        skills: list[DshSkillDefinition] = []
        decisions: dict[str, bool] = {}
        for row in rows:
            if is_writing_style(row):
                continue
            if not await skill_execution_is_allowed(
                row=row, tenant_id=tenant_id, user_id=user_id, decisions=decisions,
            ):
                continue
            try:
                skills.append(self._compile_skill(row, tools=tools, style_refs=style_refs))
            except (LookupError, PermissionError, ValueError) as exc:
                # A malformed enabled Skill must fail closed, but it must not
                # make every unrelated conversation in the tenant unavailable.
                logger.warning(
                    "skill_profile_compile_skipped source_id=%s name=%s error=%s",
                    str(row.get("id") or ""),
                    str(row.get("name") or ""),
                    str(exc),
                )
        names = [item.name for item in skills]
        if len(names) != len(set(names)):
            raise ValueError("compiled Skill Profile contains duplicate names")
        return CompiledSkillProfile(
            skills=tuple(sorted(skills, key=lambda item: item.name)),
            writing_styles=tuple(sorted(styles, key=lambda item: item.ref)),
        )

    async def _apply_agent_skill_policy(
        self, tenant_id: str, rows: list[dict[str, Any]], agent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Restrict an agent's Skills to its bound Skill ids and pinned releases.

        * ``skill_ids`` empty -> no restriction (agent inherits the user's Skills).
        * non-empty -> only those Skills are compiled for the agent.
        * every publish of a business agent records ``skill_pins`` (skillId +
          version + digest). When a pin exists, the compiled row is built from
          that immutable release snapshot instead of the live Skill, so an agent
          version (and its rollback) keeps the Skill content it shipped with.
          A missing pin release falls back to the live row (fail-open, visible).
        """
        skill_ids = [str(x).strip() for x in (agent.get("skill_ids") or []) if str(x).strip()]
        if not skill_ids:
            return rows
        wanted = set()
        for sid in skill_ids:
            wanted.add(sid)
            wanted.add("org_skill:" + sid)
        selected = {str(r.get("id") or ""): r for r in rows if str(r.get("id") or "") in wanted}
        pins = {
            str(p.get("skillId") or "").strip(): p
            for p in (agent.get("skill_pins") or [])
            if isinstance(p, dict) and str(p.get("skillId") or "").strip()
        }
        if not pins:
            return list(selected.values())
        from app.core.db import get_db
        from app.services.org_skill_adapter import adapt_release_snapshot
        db = get_db()
        for sid, pin in pins.items():
            version = str(pin.get("version") or "").strip()
            if not version:
                continue
            release = await db["organization_skill_releases"].find_one(
                {"main_id": tenant_id, "skill_id": sid, "version": version}
            )
            if not release:
                logger.warning(
                    "agent_skill_pin_release_missing tenant=%s skill_id=%s version=%s", tenant_id, sid, version,
                )
                continue
            doc = {"_id": sid, "main_id": tenant_id, "enabled": True, **dict(release.get("snapshot") or {})}
            adapted = adapt_release_snapshot(doc)
            if adapted:
                adapted["id"] = "org_skill:" + sid
                # The release snapshot pins package_id; hydrate the runtime bundle
                # fields from that exact package (the live row may have moved on).
                await self._attach_pinned_bundle(tenant_id, adapted, selected.get("org_skill:" + sid))
                selected["org_skill:" + sid] = adapted
        return list(selected.values())

    async def _attach_pinned_bundle(
        self, tenant_id: str, adapted: dict[str, Any], live: dict[str, Any] | None,
    ) -> None:
        package_id = str(adapted.get("package_id") or "")
        if not package_id:
            return
        if live and str(live.get("package_id") or "") == package_id and (
            live.get("runtime_bundle_base64") or live.get("runtime_bundle_archive_id")
        ):
            adapted["runtime_bundle_base64"] = str(live.get("runtime_bundle_base64") or "")
            adapted["runtime_bundle_archive_id"] = str(live.get("runtime_bundle_archive_id") or "")
            adapted["runtime_bundle_root"] = str(live.get("runtime_bundle_root") or "")
            return
        from app.core.db import get_db
        package = await get_db().skill_packages.find_one({"_id": package_id, "main_id": tenant_id})
        if not package:
            logger.warning(
                "agent_skill_pin_package_missing tenant=%s package_id=%s", tenant_id, package_id,
            )
            return
        resource_files = [
            item for item in package.get("files") or []
            if str(item.get("path") or "") not in {"SKILL.md", "_meta.json"}
        ]
        if not resource_files:
            return
        adapted["runtime_bundle_base64"] = str(package.get("archive_base64") or "")
        adapted["runtime_bundle_archive_id"] = str(package.get("archive_gridfs_id") or "")
        adapted["runtime_bundle_root"] = str(package.get("root_prefix") or "")

    def _compile_style(self, row: dict[str, Any]) -> WritingStyleDefinition:
        source_id = self._source_id(row)
        source_scope = self._scope(row)
        name = str(row.get("name") or "Writing standard")[:256]
        description = str(row.get("description") or row.get("summary") or "")[:2000]
        instructions = str(row.get("skill_markdown") or "").strip()
        if not instructions:
            contract = row.get("contract_json") if isinstance(row.get("contract_json"), dict) else {}
            instructions = json.dumps(contract, ensure_ascii=False, sort_keys=True)
        if not instructions:
            raise ValueError(f"writing standard has no instructions: {row.get('name')}")
        payload = {
            "source_id": source_id,
            "source_scope": source_scope,
            "name": name,
            "description": description,
            "instructions": instructions,
        }
        digest = self._digest(payload)
        return WritingStyleDefinition(
            ref=f"style-{hashlib.sha256(source_id.encode()).hexdigest()[:24]}",
            version=f"style-v-{digest[:24]}",
            source_id=source_id,
            source_scope=source_scope,
            name=name,
            description=description,
            instructions=instructions[:50_000],
        )

    def _compile_skill(
        self,
        row: dict[str, Any],
        *,
        tools: tuple[ToolProfileDefinition, ...],
        style_refs: dict[str, str],
    ) -> DshSkillDefinition:
        source_id = self._source_id(row)
        workflow = bool(workflow_nodes(row)) or str(row.get("skill_type") or "") == "composite_task"
        if workflow:
            content, capability_refs = compile_workflow_body(row, tools=tools, style_refs=style_refs)
            kind = "workflow"
        else:
            content = str(row.get("skill_markdown") or "").strip()
            if not content:
                raise ValueError(f"Skill has no native instructions: {row.get('name')}")
            capability_refs = ()
            kind = "ordinary"
        description = str(row.get("description") or row.get("summary") or row.get("name") or "Skill").strip()[:2000]
        when_to_use = str(row.get("notes") or row.get("applicable_scenarios") or description)[:4000]
        source_scope = self._scope(row)
        native_name = self._native_name(str(row.get("package_slug") or row.get("name") or "skill"), source_id)
        payload = {
            "name": native_name,
            "display_name": str(row.get("name") or native_name).strip()[:256],
            "source_id": source_id,
            "source_scope": source_scope,
            "kind": kind,
            "description": description,
            "when_to_use": when_to_use,
            "content": content,
            "capability_refs": capability_refs,
            "bundle_digest": str(row.get("package_digest") or ""),
        }
        return DshSkillDefinition(
            name=native_name,
            display_name=payload["display_name"],
            version=f"skill-v-{self._digest(payload)[:24]}",
            source_id=source_id,
            source_scope=source_scope,
            kind=kind,
            description=description,
            when_to_use=when_to_use,
            content=content[:100_000],
            capability_refs=capability_refs,
            bundle_digest=str(row.get("package_digest") or ""),
            bundle_root=str(row.get("runtime_bundle_root") or ""),
            bundle_archive_base64=str(row.get("runtime_bundle_base64") or ""),
            bundle_archive_id=str(row.get("runtime_bundle_archive_id") or ""),
            model_invocable=bool(row.get("model_invocable", True)),
            user_invocable=bool(row.get("user_invocable", True)),
        )

    @staticmethod
    def _native_name(label: str, source_id: str) -> str:
        ascii_label = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "askai-skill"
        digest = hashlib.sha256(source_id.encode()).hexdigest()[:10]
        return f"{ascii_label[:90].strip('-')}-{digest}"

    @staticmethod
    def _source_id(row: dict[str, Any]) -> str:
        value = str(row.get("id") or "").strip()
        if not value:
            raise ValueError("Skill source id is empty")
        return value

    @staticmethod
    def _scope(row: dict[str, Any]) -> str:
        return "organization" if str(row.get("visibility") or "").lower() == "organization" or str(row.get("source") or "") == "org_db" else "personal"

    @staticmethod
    def _digest(payload: dict[str, Any]) -> str:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode()).hexdigest()

    @staticmethod
    def _style_ref_aliases(styles: tuple[WritingStyleDefinition, ...]) -> dict[str, str]:
        """Accept the two IDs already used by the control plane for org Skills.

        The employee/runtime adapter exposes ``org_skill:<mongo-id>`` while an
        organization Workflow stores ``boundWritingSkillId`` as the raw Mongo
        ID.  Both identify the same authorized immutable style.  Ambiguous raw
        aliases are deliberately removed instead of selecting one silently.
        """
        aliases = {item.source_id: item.ref for item in styles}
        ambiguous: set[str] = set()
        for item in styles:
            if not item.source_id.startswith("org_skill:"):
                continue
            raw_id = item.source_id.removeprefix("org_skill:")
            existing = aliases.get(raw_id)
            if existing is not None and existing != item.ref:
                ambiguous.add(raw_id)
            else:
                aliases[raw_id] = item.ref
        for raw_id in ambiguous:
            aliases.pop(raw_id, None)
        return aliases
