"""One owner's approved facts. No transcript, embeddings, tools, or implicit writes."""
from dataclasses import dataclass
from typing import Protocol, Tuple
import json
import re


@dataclass(frozen=True)
class Fact:
    scope: str
    kind: str
    value: str

    @property
    def key(self):
        return self.scope.casefold(), self.kind

    def validate(self):
        if not (all(isinstance(x, str) for x in (self.scope, self.kind, self.value))
                and re.fullmatch(r"[\w-]{2,20}", self.scope)
                and self.kind in ("偏好", "经验", "决定")
                and 1 <= len(self.value) <= 80 and self.value.strip() == self.value
                and self.value.isprintable()):
            raise ValueError


Facts = Tuple[Fact, ...]


class Store(Protocol):
    def read(self) -> Facts: ...
    def replace(self, facts: Facts) -> None: ...


def encode(facts: Facts) -> bytes:
    if len(facts) > 50:
        raise ValueError
    for fact in facts:
        fact.validate()
    if len({f.key for f in facts}) != len(facts):
        raise ValueError
    return json.dumps({"version": 1, "facts": [vars(f) for f in facts]},
                      ensure_ascii=False, sort_keys=True).encode()


def decode(data: bytes) -> Facts:
    doc = json.loads(data)
    if (not isinstance(doc, dict) or set(doc) != {"version", "facts"}
            or doc["version"] != 1 or not isinstance(doc["facts"], list)):
        raise ValueError
    facts = tuple(Fact(**item) for item in doc["facts"])
    encode(facts)
    return facts


def update(store: Store, previous, replacement):
    """Compare the current value with the one the owner saw before confirming."""
    key = (previous or replacement).key
    rows = store.read()
    if next((r for r in rows if r.key == key), None) != previous:
        raise ValueError
    if replacement and replacement.key != key:
        raise ValueError
    others = tuple(r for r in rows if r.key != key)
    store.replace(others + ((replacement,) if replacement else ()))


def recall(store: Store, question: str) -> Facts:
    # Literal scope only, narrowest first. No broad fallback to all stored facts.
    matches = [f for f in store.read() if f.scope.casefold() in question.casefold()]
    return tuple(sorted(matches, key=lambda f: -len(f.scope))[:2])
