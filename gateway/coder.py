"""Code a text on its way out, restore it on its way back.

A Session is one conversation. It remembers the exact spelling behind every
code it produced, so a name comes back the way the user wrote it, and keeps
per-kind counts for the log. The vault is the fallback for codes produced in
an earlier conversation.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from .codes import CODE_RE, Vault, make_code
from .detectors import DETECTORS, Hit
from .names import NameIndex


@dataclass
class Session:
    spellings: dict[str, str] = field(default_factory=dict)
    coded: Counter = field(default_factory=Counter)
    restored: Counter = field(default_factory=Counter)
    unknown: int = 0
    record: bool = True              # False in measure mode: count, keep nothing


class Sessions:
    """Most recent conversations, bounded."""

    def __init__(self, limit: int = 500):
        self.limit = limit
        self._items: OrderedDict[str, Session] = OrderedDict()

    def get(self, key: str) -> Session:
        if key in self._items:
            self._items.move_to_end(key)
        else:
            self._items[key] = Session()
            if len(self._items) > self.limit:
                self._items.popitem(last=False)
        return self._items[key]


class Coder:
    def __init__(self, key: bytes, names: NameIndex, vault: Vault, allow_emails: frozenset[str] = frozenset()):
        if len(key) < 32:
            raise ValueError("the coding key must be at least 32 bytes")
        self._key, self.names, self.vault, self.allow_emails = key, names, vault, allow_emails

    # ---------------------------------------------------------------- finding --
    def find(self, text: str) -> list[Hit]:
        protected = [(m.start(), m.end()) for m in CODE_RE.finditer(text)]   # never code a code
        candidates: list[Hit] = []
        for detector in DETECTORS:
            candidates += detector(text, self.allow_emails) if detector.__name__ == "emails" else detector(text)
        candidates += [Hit(h.start, h.end, "PERSON", h.normalised) for h in self.names.find(text)]

        chosen: list[Hit] = []
        for hit in candidates:                       # earlier detectors win overlaps
            hit = self._widen(text, hit)
            if any(hit.start < e and s < hit.end for s, e in protected):
                continue
            if any(hit.start < c.end and c.start < hit.end for c in chosen):
                continue
            chosen.append(hit)
        return sorted(chosen, key=lambda h: h.start)

    @staticmethod
    def _widen(text: str, hit: Hit) -> Hit:
        """A code glued to ASCII letters or digits would not be recognised on the way
        back, so the coded span takes in any it touches ("Omar123" is coded whole)."""
        s, e = hit.start, hit.end
        while s > 0 and text[s - 1].isascii() and text[s - 1].isalnum():
            s -= 1
        while e < len(text) and text[e].isascii() and text[e].isalnum():
            e += 1
        if (s, e) == (hit.start, hit.end):
            return hit
        return Hit(s, e, hit.category, hit.normalised + "|" + text[s:hit.start] + "|" + text[hit.end:e])

    # ------------------------------------------------------------ coding/restoring --
    def code(self, text: str, session: Session) -> str:
        out, pos = [], 0
        for hit in self.find(text):
            value = text[hit.start:hit.end]
            code = make_code(self._key, hit.category, hit.normalised)
            out += [text[pos:hit.start], code]
            pos = hit.end
            session.coded[hit.category] += 1
            if session.record:
                session.spellings[code] = value
                self.vault.put(code, value)
        out.append(text[pos:])
        return "".join(out)

    def restore(self, text: str, session: Session) -> str:
        def swap(m):
            code = m.group()
            value = session.spellings.get(code) or self.vault.get(code)
            if value is None:
                session.unknown += 1                 # invented or mangled by the model: left as written
                return code
            session.restored[code.split("_")[0]] += 1
            return value
        return CODE_RE.sub(swap, text)
