"""MOVO UI protocol v2: unified directives, persisted interactions and payloads.

Submodules are intentionally not imported eagerly:

* ``protocol``     — envelope parsing/validation, type registry, public view
* ``interactions`` — Mongo persistence + atomic interaction state machine
* ``service``      — ``handle_tool_ui`` used by the turn runner, default handlers
* ``jobs``         — owned by the job-hub module (``register_job``)
"""

from __future__ import annotations

__all__ = ["protocol", "interactions", "service"]
