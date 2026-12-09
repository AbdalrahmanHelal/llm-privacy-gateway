"""Find known people's names in mixed Arabic and English text.

Names come from a list (in production: the organisation's own records). Each
full name is stored in a trie together with the short forms people actually
write: first two names, first and last, first three. Matching is done on
normalised words, so these all find the same person:

    "Omar Farouk"  "omar farouk nasser"  "أحمد سامي الشريف"  "بأحمد سامي"  "لأحمد الشريف"

Arabic is normalised the way names are written in practice: diacritics and
tatweel removed, hamza/alef forms folded, ة -> ه, ى -> ي, a leading "ال"
dropped. A one-letter prefix (و ب ل) in front of the first name is allowed and
stays outside the code. Arabic, Latin and digit runs are separate words, so a
name glued to a number ("Omar123") is still found.

A single given name on its own is never coded: in Arabic most given names are
also everyday words, and coding them would scramble half of every sentence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_AR_MARKS = re.compile(r"[\u0640\u064b-\u0652\u0670]")
_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})
_WORD = re.compile(r"[A-Za-z]+|[\u0621-\u063a\u0641-\u064a\u0640\u064b-\u0652\u0670]+|\d+")
_PREFIXES = "وبل"
_GAP = re.compile(r"[ \u00a0]+")          # names never cross a comma, tab, newline or table cell


def normalise_word(word: str) -> str:
    w = _AR_MARKS.sub("", word).translate(_FOLD).lower()
    if w.startswith("ال") and len(w) > 4:
        w = w[2:]
    return w


@dataclass(frozen=True)
class NameHit:
    start: int
    end: int
    normalised: str


class NameIndex:
    def __init__(self, names: list[str] = ()):
        self._root: dict = {}
        self.count = 0
        for name in names:
            self.add(name)

    def add(self, full_name: str) -> None:
        words = [normalise_word(w) for w in _WORD.findall(full_name)]
        if len(words) < 2:
            return                                   # single names are never coded
        forms = {tuple(words), tuple(words[:2]), (words[0], words[-1]), tuple(words[:3])}
        for form in forms:
            node = self._root
            for w in form:
                node = node.setdefault(w, {})
            node["$"] = True
        self.count += 1

    def find(self, text: str) -> list[NameHit]:
        tokens = [(m.start(), m.end(), m.group()) for m in _WORD.finditer(text)]
        hits: list[NameHit] = []
        i = 0
        while i < len(tokens):
            best = None
            for skip in (0, 1):                      # 1: try without a و/ب/ل prefix on the first word
                first = tokens[i][2]
                if skip and not (len(first) > 3 and first[0] in _PREFIXES):
                    continue
                node, j, words = self._root, i, []
                while j < len(tokens):
                    s, e, raw = tokens[j]
                    if j > i and not _GAP.fullmatch(text[tokens[j - 1][1]:s]):
                        break
                    w = normalise_word(raw[skip:] if j == i else raw)
                    if w not in node:
                        break
                    node, words = node[w], words + [w]
                    j += 1
                    if "$" in node and (best is None or j > best[1]):
                        best = (tokens[i][0] + skip, j, " ".join(words))
            if best:
                start, j, norm = best
                hits.append(NameHit(start, tokens[j - 1][1], norm))
                i = j
            else:
                i += 1
        return hits
