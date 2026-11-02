"""版と、いま動いているコードがいつのものか。

cmd（run-messertext.cmd）は src をそのまま動かし、exe は作った時点のコードで固まる。
どちらで動いているか・いつのコードかが分からないと「直したのに反映されない」の切り分けができない（2026-11-02）。
exe の作成日時とコミットは、scripts/build-exe.cmd が scripts/write_build_info.py で _build_info.py に書く。
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

__version__ = "0.3.0"

PACKAGE_DIR = Path(__file__).resolve().parent


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _source_mtime() -> datetime:
    return datetime.fromtimestamp(max(p.stat().st_mtime for p in PACKAGE_DIR.rglob("*.py")))


def build_info() -> dict:
    """{"kind": "exe"|"ソース", "when": datetime|None, "commit": str}"""
    if is_frozen():
        try:
            from . import _build_info  # build-exe.cmd が書く

            return {"kind": "exe", "when": datetime.fromisoformat(_build_info.BUILT), "commit": _build_info.COMMIT}
        except (ImportError, AttributeError, ValueError):
            return {"kind": "exe", "when": None, "commit": ""}
    return {"kind": "ソース", "when": _source_mtime(), "commit": ""}


def short_label() -> str:
    """窓の右下に出す短い表記。例: 0.2.0 ソース 11/02 15:20"""
    info = build_info()
    when = info["when"].strftime("%m/%d %H:%M") if info["when"] else "日時不明"
    return f"{__version__} {info['kind']} {when}"


def long_text() -> str:
    info = build_info()
    when = info["when"].strftime("%Y-%m-%d %H:%M") if info["when"] else "不明"
    what = "作成" if info["kind"] == "exe" else "ソースの最終更新"
    lines = [f"MesserText {__version__}", f"起動: {info['kind']}（{what} {when}）"]
    if info["kind"] == "exe":
        lines.append(f"コミット: {info['commit'] or '（コミットなし）'}")
    lines.append(f"Python {sys.version.split()[0]}")
    return "\n".join(lines)


def asset(name: str) -> Path:
    """アイコンなどの置き場。exe でも src でも messertext/assets/ に置く（build-exe.cmd の --add-data）。"""
    return PACKAGE_DIR / "assets" / name
