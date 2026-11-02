"""暗号化しない設定（保管庫の場所・窓の大きさなど）と、DPAPI で記憶した鍵。

置き場所は %APPDATA%\\MesserText\\config.json。メモの中身はここに書かない。
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from . import dpapi

DEFAULTS = {
    "vault_path": "",
    "font_px": 16,  # エディタの文字の大きさ（偶数ピクセル。全角を半角のちょうど 2 倍にするため）
    "ruler": True,  # エディタの上の目盛り
    "ruler_columns": 80,  # 縦線を引く桁（半角で数える。0 で引かない）
    "word_wrap": True,
    "auto_lock_minutes": 15,  # 0 で自動ロックしない
    "geometry": "",
    "splitter": "",
    "remembered": {},  # 保管庫の絶対パス（小文字）→ DPAPI で包んだ鍵（base64）
    "show_whitespace": True,  # 全角スペース・タブ・行末の空白に印を付ける
    "vertical_rotate_latin": False,  # 縦書きで半角の英数字を寝かせる（既定は 1 字ずつ立てる）
    # 保管庫 → {メモの id: [カーソル, 選択の起点, 縦スクロール, 横スクロール]}。位置の数字だけで中身は書かない
    "cursor_positions": {},
}


def app_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "MesserText"


def default_vault_path() -> Path:
    return app_dir() / "vault.messer"


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or (app_dir() / "config.json")
        self.data = dict(DEFAULTS)
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                self.data.update({k: v for k, v in loaded.items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
        os.replace(tmp, self.path)

    # ---- 鍵の記憶 ---------------------------------------------------------

    @staticmethod
    def _vault_id(vault_path: Path) -> str:
        return str(Path(vault_path).resolve()).lower()

    vault_id = _vault_id

    def remember_key(self, vault_path: Path, key: bytes) -> None:
        wrapped = dpapi.protect(key)
        self.data["remembered"] = dict(self.data["remembered"])
        self.data["remembered"][self._vault_id(vault_path)] = base64.b64encode(wrapped).decode("ascii")
        self.save()

    def recall_key(self, vault_path: Path) -> bytes | None:
        b64 = self.data["remembered"].get(self._vault_id(vault_path))
        if not b64 or not dpapi.available():
            return None
        try:
            return dpapi.unprotect(base64.b64decode(b64))
        except (OSError, ValueError):
            return None

    def forget_key(self, vault_path: Path) -> None:
        rem = dict(self.data["remembered"])
        if rem.pop(self._vault_id(vault_path), None) is not None:
            self.data["remembered"] = rem
            self.save()

    def is_remembered(self, vault_path: Path) -> bool:
        return self._vault_id(vault_path) in self.data["remembered"]
