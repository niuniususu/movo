"""In-memory admin DB fakes used by the pack apply test."""
from __future__ import annotations

from copy import deepcopy


def _matches(row: dict, query: dict) -> bool:
    for key, expected in query.items():
        value = row.get(key)
        if isinstance(expected, dict):
            if "$in" not in expected:
                raise AssertionError(f"unsupported query operator: {expected}")
            if value not in expected["$in"]:
                return False
        elif value != expected:
            return False
    return True


class Cursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key_or_list, direction=None):
        specs = key_or_list if isinstance(key_or_list, list) else [(key_or_list, direction or 1)]
        for key, order in reversed(specs):
            self.rows.sort(key=lambda row: row.get(key), reverse=(order == -1))
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    async def to_list(self, length=None):
        return self.rows if length is None else self.rows[:length]

    def __aiter__(self):
        async def generate():
            for row in self.rows:
                yield row

        return generate()


class Collection:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    def find(self, query, projection=None):
        return Cursor([deepcopy(row) for row in self.rows if _matches(row, query)])

    async def find_one(self, query):
        return next((deepcopy(row) for row in self.rows if _matches(row, query)), None)

    async def insert_one(self, doc):
        self.rows.append(deepcopy(doc))

    async def update_one(self, query, update, upsert=False):
        for row in self.rows:
            if _matches(row, query):
                row.update(deepcopy(update.get("$set", {})))
                for key in update.get("$unset", {}):
                    row.pop(key, None)
                return
        if upsert:
            self.rows.append(deepcopy(update.get("$set", {})))

    async def delete_one(self, query):
        for index, row in enumerate(self.rows):
            if _matches(row, query):
                self.rows.pop(index)
                return
