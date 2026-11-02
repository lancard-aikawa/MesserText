"""メモの絞り込みと全文検索。

検索語の書き方:
    りんご みかん      両方を含む（AND。全角スペースでも区切れる）
    "東京 駅"          ひとかたまりの語句
    -みかん            含まないもの
    りんご OR みかん   どちらか（OR は大文字）
大文字・小文字と、全角・半角の英数字は区別しない。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .store import Note

NO_PROJECT = ""  # 案件の絞り込みで「案件なし」を表す値
SECRET_MASK = "●●●●●●（シークレット）"


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


@dataclass
class Query:
    groups: list[list[str]] = field(default_factory=list)  # 外側 AND、内側 OR
    excludes: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.groups and not self.excludes

    @property
    def positive_terms(self) -> list[str]:
        return [t for g in self.groups for t in g]


_TOKEN = re.compile(r'(-?)"([^"]*)"?|(\S+)')


def parse_query(text: str) -> Query:
    text = text.replace("　", " ")
    tokens: list[tuple[bool, str]] = []
    for m in _TOKEN.finditer(text):
        if m.group(3) is not None:
            raw = m.group(3)
            neg = raw.startswith("-") and len(raw) > 1
            word = raw[1:] if neg else raw
            if raw == "OR":
                tokens.append((False, "\0OR"))
                continue
        else:
            neg = bool(m.group(1))
            word = m.group(2)
        word = normalize(word)
        if word:
            tokens.append((neg, word))

    q = Query()
    pending_or = False
    for neg, word in tokens:
        if word == "\0OR":
            pending_or = bool(q.groups)
            continue
        if neg:
            q.excludes.append(word)
        elif pending_or:
            q.groups[-1].append(word)
        else:
            q.groups.append([word])
        pending_or = False
    return q


@dataclass
class Filter:
    text: str = ""
    category: str | None = None  # None ならすべて
    projects: set[str] | None = None  # None なら絞らない。NO_PROJECT で「案件なし」
    months: set[str] | None = None  # "YYYY-MM"。None なら絞らない
    date_from: str = ""  # "YYYY-MM-DD"。空なら絞らない
    date_to: str = ""
    secret_only: bool = False
    pinned_only: bool = False
    search_in: tuple[str, ...] = ("title", "body", "project", "category")


@dataclass
class Hit:
    note: Note
    snippet: str
    match_count: int


def _haystack(note: Note, fields: tuple[str, ...]) -> str:
    return "\n".join(normalize(getattr(note, f)) for f in fields)


def matches(note: Note, q: Query, fields: tuple[str, ...]) -> bool:
    if q.empty:
        return True
    hay = _haystack(note, fields)
    if any(t in hay for t in q.excludes):
        return False
    return all(any(t in hay for t in group) for group in q.groups)


def count_matches(note: Note, q: Query, fields: tuple[str, ...]) -> int:
    hay = _haystack(note, fields)
    return sum(hay.count(t) for t in q.positive_terms)


def snippet(note: Note, q: Query, width: int = 60) -> str:
    """本文のうち、最初に検索語が出てくるあたりを 1 行で返す。"""
    if note.secret:
        return SECRET_MASK
    body = note.body
    flat = re.sub(r"\s+", " ", body).strip()
    if q.empty or not flat:
        return flat[:width]
    norm = normalize(flat)
    # NFKC で長さが変わる文字はまれなので、位置は正規化後の文字列で取り、元の文字列を切る。
    # 長さがずれたときは正規化後の文字列を出す
    src = flat if len(norm) == len(flat) else norm
    pos = min((p for p in (norm.find(t) for t in q.positive_terms) if p >= 0), default=-1)
    if pos < 0:
        return flat[:width]
    start = max(0, pos - width // 3)
    end = min(len(src), start + width)
    return ("…" if start > 0 else "") + src[start:end] + ("…" if end < len(src) else "")


def apply(notes: list[Note], flt: Filter) -> list[Hit]:
    q = parse_query(flt.text)
    out: list[Hit] = []
    for n in notes:
        if flt.category is not None and n.category != flt.category:
            continue
        if flt.projects is not None and n.project not in flt.projects:
            continue
        if flt.months is not None and n.date[:7] not in flt.months:
            continue
        if flt.date_from and n.date < flt.date_from:
            continue
        if flt.date_to and n.date > flt.date_to:
            continue
        if flt.secret_only and not n.secret:
            continue
        if flt.pinned_only and not n.pinned:
            continue
        if not matches(n, q, flt.search_in):
            continue
        cnt = count_matches(n, q, flt.search_in) if not q.empty else 0
        out.append(Hit(n, snippet(n, q), cnt))
    # ピン留め → 日付の新しい順 → 更新の新しい順（安定ソートを重ねる）
    out.sort(key=lambda h: h.note.updated, reverse=True)
    out.sort(key=lambda h: h.note.date, reverse=True)
    out.sort(key=lambda h: not h.note.pinned)
    return out
