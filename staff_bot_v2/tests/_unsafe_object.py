# -*- coding: utf-8 -*-
"""Test fixture class for test_postgres_durability.py, NOT for production.

Has to live in its own module, importable by name
(`staff_bot_v2.tests._unsafe_object`), because that's how the real gap works:
LangGraph's deserializer does `importlib.import_module(module)` +
`getattr(class)(*args)` with whatever module/class comes IN the saved
checkpoint, not a fixed list of dangerous types. Any importable class in the
process works to prove the same mechanism -- this one is harmless on purpose
(it only records that it got constructed), but stands in for one that
wouldn't be. It's a dataclass because that's how `_msgpack_default`
(jsonplus.py line 489) decides an arbitrary object can be reconstructed by
module+class+kwargs -- not just any Python object, only dataclasses,
NamedTuple, Pydantic, etc.
"""
from dataclasses import dataclass

constructions = []


@dataclass
class UnsafeObject:
    mark: str = "reconstructed"

    def __post_init__(self):
        constructions.append(self.mark)
