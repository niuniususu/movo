# Domain Docs

This repository uses **single-context** domain documentation: one repository shares a single `GLOSSARY.md` at the root, and architecture decisions live in `docs/adr/`. There is no `GLOSSARY-MAP.md` and no per-subproject `GLOSSARY.md`.

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root — MOVO's domain language (business agent, business pack, standard block, artifact, tool catalog, …).
- **`docs/adr/`**: read ADRs that touch the area you're about to work in.
- **`docs/README.md`** — the doc map: which documents are authoritative and which are historical.

If any of these files or directories don't exist, **proceed silently**. Don't flag their absence; don't suggest creating them upfront. The `/domain-modeling` skill (reached via `/grill-with-docs` and `/improve-codebase-architecture`) creates them lazily when terms or decisions actually get resolved.

## File structure

Single-context repo:

```
/
├── AGENTS.md
├── GLOSSARY.md
├── docs/
│   ├── adr/
│   │   ├── 0001-example-decision.md
│   │   └── 0002-example-decision.md
│   └── agents/
│       ├── domain.md
│       ├── issue-tracker.md
│       └── triage-labels.md
├── apps/
└── services/
```

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently overriding:

> _Contradicts ADR-0007 (event-sourced orders), but worth reopening because…_
