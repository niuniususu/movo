"""Domain errors for hot-note collection, translated to HTTP at the route layer."""
from __future__ import annotations


class HotNotesError(Exception):
    """Expected collection failure with a stable code for the admin UI."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
