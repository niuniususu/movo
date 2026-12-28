"""Dependency-free async in-memory MongoDB stand-in for knowledge-loop tests."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any


def _field(row: dict[str, Any], key: str) -> Any:
    return row.get(key)


def _matches(row: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(row, sub) for sub in expected):
                return False
            continue
        value = _field(row, key)
        if isinstance(expected, dict):
            for operator, operand in expected.items():
                if operator == "$in":
                    if value not in operand:
                        return False
                elif operator == "$nin":
                    if value in operand:
                        return False
                elif operator == "$ne":
                    if value == operand:
                        return False
                elif operator == "$exists":
                    if (key in row) != bool(operand):
                        return False
                else:
                    raise AssertionError(f"unsupported query operator: {operator}")
        elif expected is None:
            if value is not None:
                return False
        elif value != expected:
            return False
    return True


def _sort_key(value: Any) -> tuple[int, Any]:
    if value is None:
        return (1, 0)
    if isinstance(value, datetime):
        return (0, value.timestamp())
    if isinstance(value, (int, float)):
        return (0, value)
    return (0, str(value))


def _project(row: dict[str, Any], projection: dict[str, Any] | None) -> dict[str, Any]:
    if not projection:
        return deepcopy(row)
    included = [key for key, flag in projection.items() if flag]
    if not included:
        included = list(row.keys())
    out = {key: deepcopy(row[key]) for key in included if key in row}
    if projection.get("_id", 1) and "_id" in row:
        out.setdefault("_id", deepcopy(row["_id"]))
    return out


class AsyncCursor:
    def __init__(self, rows: list[dict[str, Any]], cursor: Any = None):
        self._rows = rows
        self._cursor = cursor

    def sort(self, key_or_list, direction=None):
        specs = key_or_list if isinstance(key_or_list, list) else [(key_or_list, direction or 1)]
        for key, order in reversed(specs):
            self._rows.sort(key=lambda row: _sort_key(row.get(key)), reverse=(order == -1))
        return self

    def skip(self, amount: int):
        self._rows = self._rows[amount:]
        return self

    def limit(self, amount: int):
        self._rows = self._rows[:amount]
        return self

    async def to_list(self, length: int | None = None):
        return self._rows if length is None else self._rows[:length]

    def __aiter__(self):
        async def generate():
            for row in self._rows:
                yield row

        return generate()


class AsyncCollection:
    def __init__(self, name: str):
        self.name = name
        self.rows: list[dict[str, Any]] = []

    def find(self, query: dict[str, Any] | None = None, projection: dict[str, Any] | None = None):
        matched = [_project(row, projection) for row in self.rows if _matches(row, query or {})]
        return AsyncCursor(matched)

    async def find_one(self, query: dict[str, Any] | None = None, projection: dict[str, Any] | None = None):
        for row in self.rows:
            if _matches(row, query or {}):
                return _project(row, projection)
        return None

    async def count_documents(self, query: dict[str, Any] | None = None) -> int:
        return sum(1 for row in self.rows if _matches(row, query or {}))

    async def insert_one(self, doc: dict[str, Any]):
        self.rows.append(deepcopy(doc))
        return doc

    async def insert_many(self, docs: list[dict[str, Any]]):
        for doc in docs:
            self.rows.append(deepcopy(doc))
        return docs

    async def create_index(self, keys, **kwargs):
        return "ok"

    async def distinct(self, key: str, query: dict[str, Any] | None = None):
        values: list[Any] = []
        for row in self.rows:
            if _matches(row, query or {}) and key in row and row[key] not in values:
                values.append(row[key])
        return values


class AsyncDatabase:
    def __init__(self):
        self.raw = self
        self._collections: dict[str, AsyncCollection] = {}

    def __getitem__(self, name: str) -> AsyncCollection:
        if name not in self._collections:
            self._collections[name] = AsyncCollection(name)
        return self._collections[name]

    def __getattr__(self, name: str) -> AsyncCollection:
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]
