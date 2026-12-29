"""エディタの検索・置換の中身（Qt に依存しない）。

位置は Python の文字（コードポイント）で数える。Qt の QTextCursor は UTF-16 の単位で数えるので、
絵文字などを含むときは to_utf16() で直してから渡す。
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FindOptions:
    pattern: str
    case: bool = False
    word: bool = False
    regex: bool = False

    def compile(self) -> re.Pattern | None:
        """パターンが空なら None。正規表現の誤りは re.error を投げる。"""
        if not self.pattern:
            return None
        body = self.pattern if self.regex else re.escape(self.pattern)
        if self.word:
            # 日本語には単語の境界が無いので、英数字と _ の並びの切れ目で区切る
            body = rf"(?<![0-9A-Za-z_]){body}(?![0-9A-Za-z_])"
        flags = re.MULTILINE
        if not self.case:
            flags |= re.IGNORECASE
        return re.compile(body, flags)


def find_all(text: str, opts: FindOptions, limit: int = 100_000) -> list[tuple[int, int]]:
    rx = opts.compile()
    if rx is None:
        return []
    out = []
    for m in rx.finditer(text):
        if m.end() == m.start():
            continue  # 空の一致（^ など）は数えない
        out.append(m.span())
        if len(out) >= limit:
            break
    return out


def expand_replacement(opts: FindOptions, match_text: str, replacement: str) -> str:
    """1 つの一致を置き換えた後の文字列。正規表現なら \\1 や \\g<name> を展開する。"""
    if not opts.regex:
        return replacement
    rx = opts.compile()
    m = rx.fullmatch(match_text) if rx else None
    return m.expand(replacement) if m else replacement


def replace_all(text: str, opts: FindOptions, replacement: str) -> tuple[str, int]:
    rx = opts.compile()
    if rx is None:
        return text, 0
    if opts.regex:
        repl = lambda m: m.expand(replacement) if m.end() > m.start() else m.group(0)  # noqa: E731
    else:
        repl = lambda m: replacement  # noqa: E731
    count = 0

    def counting(m):
        nonlocal count
        if m.end() > m.start():
            count += 1
        return repl(m)

    return rx.sub(counting, text), count


_TRAILING_WS = re.compile(r"[ \t　]+$")


def whitespace_marks(line: str) -> list[tuple[int, str, bool]]:
    """1 行のうち印を付ける空白: (位置, 種類, 行末か)。種類は "zenkaku"（全角スペース）・"tab"・"space"。
    半角スペースは行末にあるときだけ（文中の半角スペースまで印を付けるとうるさい）。"""
    m = _TRAILING_WS.search(line)
    trail_from = m.start() if m else len(line)
    out = []
    for i, ch in enumerate(line):
        trailing = i >= trail_from
        if ch == "　":
            out.append((i, "zenkaku", trailing))
        elif ch == "\t":
            out.append((i, "tab", trailing))
        elif ch == " " and trailing:
            out.append((i, "space", True))
    return out


# 日本語の文は空白で区切らずに続くので（「https://example.com/を見る」）、ASCII の URL の文字だけを拾う
_URL = re.compile(r"(?<![0-9A-Za-z])https?://[0-9A-Za-z\[][0-9A-Za-z\-._~:/?#\[\]@!$&'()*+,;=%]*", re.IGNORECASE)


def find_urls(text: str) -> list[tuple[int, int]]:
    """本文の http / https の URL の範囲。文の句読点と、対になっていない閉じ括弧は含めない。"""
    out = []
    for m in _URL.finditer(text):
        url = m.group()
        while url:
            last = url[-1]
            if last in ".,:;!?'" or (last == ")" and url.count(")") > url.count("(")) or (
                    last == "]" and url.count("]") > url.count("[")):
                url = url[:-1]
            else:
                break
        out.append((m.start(), m.start() + len(url)))
    return out


def to_utf16(text: str, positions: list[int]) -> list[int]:
    """コードポイントの位置（昇順）を UTF-16 の位置に直す。"""
    if text.isascii() or all(ord(c) < 0x10000 for c in text):
        return list(positions)
    out = []
    acc = 0
    prev = 0
    for p in positions:
        acc += sum(2 if ord(c) >= 0x10000 else 1 for c in text[prev:p])
        prev = p
        out.append(acc)
    return out


def from_utf16(text: str, pos16: int) -> int:
    """UTF-16 の位置をコードポイントの位置に直す。"""
    acc = 0
    for i, c in enumerate(text):
        if acc >= pos16:
            return i
        acc += 2 if ord(c) >= 0x10000 else 1
    return len(text)
