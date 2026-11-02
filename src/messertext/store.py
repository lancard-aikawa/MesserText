"""メモの保管庫。中身は 1 つの JSON を丸ごと暗号化して 1 ファイルに置く。

書き込みは一時ファイル → os.replace で入れ替える。入れ替える前の版は .bak1〜.bakN に回す。
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import crypto

FORMAT_VERSION = 1
BACKUP_GENERATIONS = 5
UNCATEGORIZED = "未分類"
DEFAULT_CATEGORIES = ["メモ", "シークレット", "作業ログ"]


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def today_iso() -> str:
    return date.today().isoformat()


@dataclass
class Note:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    title: str = ""
    body: str = ""
    category: str = ""
    project: str = ""
    date: str = field(default_factory=today_iso)  # YYYY-MM-DD。利用者が変えられる「メモの日付」
    secret: bool = False
    pinned: bool = False
    created: str = field(default_factory=now_iso)
    updated: str = field(default_factory=now_iso)
    deleted: str = ""  # 空でなければゴミ箱の中（削除した時刻）

    @classmethod
    def from_dict(cls, d: dict) -> "Note":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)

    @property
    def display_title(self) -> str:
        if self.title.strip():
            return self.title.strip()
        for line in self.body.splitlines():
            if line.strip():
                return line.strip()[:60]
        return "(無題)"


class Vault:
    def __init__(self, path: Path, key: bytes, params: crypto.KdfParams, data: dict):
        self.path = Path(path)
        self.key = key
        self.params = params
        self.categories: list[str] = list(data.get("categories") or [])
        self.notes: list[Note] = [Note.from_dict(n) for n in data.get("notes", [])]
        self.settings: dict = dict(data.get("settings") or {})
        self.dirty = False

    # ---- 開く・作る -------------------------------------------------------

    @classmethod
    def create(cls, path: Path, password: str) -> "Vault":
        params = crypto.KdfParams.new()
        key = crypto.derive_key(password, params)
        v = cls(path, key, params, {"categories": list(DEFAULT_CATEGORIES)})
        v.save()
        return v

    @classmethod
    def open(cls, path: Path, password: str) -> "Vault":
        blob = Path(path).read_bytes()
        params = crypto.read_params(blob)
        key = crypto.derive_key(password, params)
        return cls._from_blob(path, blob, key, params)

    @classmethod
    def open_with_key(cls, path: Path, key: bytes) -> "Vault":
        blob = Path(path).read_bytes()
        params = crypto.read_params(blob)
        return cls._from_blob(path, blob, key, params)

    @classmethod
    def _from_blob(cls, path, blob, key, params) -> "Vault":
        data = json.loads(crypto.decrypt(blob, key).decode("utf-8"))
        if data.get("version", 1) > FORMAT_VERSION:
            raise ValueError("新しい版の MesserText で作られた保管庫です")
        return cls(path, key, params, data)

    # ---- 保存 -------------------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "version": FORMAT_VERSION,
            "categories": self.categories,
            "notes": [asdict(n) for n in self.notes],
            "settings": self.settings,
        }

    def save(self) -> None:
        plaintext = json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))
        blob = crypto.encrypt(plaintext.encode("utf-8"), self.key, self.params)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        if self.path.exists():
            self._rotate_backups()
        os.replace(tmp, self.path)
        self.dirty = False

    def _rotate_backups(self) -> None:
        def bak(i: int) -> Path:
            return self.path.with_name(f"{self.path.name}.bak{i}")

        bak(BACKUP_GENERATIONS).unlink(missing_ok=True)
        for i in range(BACKUP_GENERATIONS - 1, 0, -1):
            if bak(i).exists():
                os.replace(bak(i), bak(i + 1))
        # 元のファイルは置き換えるのでコピーではなく移動でよい
        os.replace(self.path, bak(1))

    def change_password(self, new_password: str) -> None:
        self.params = crypto.KdfParams.new()
        self.key = crypto.derive_key(new_password, self.params)
        self.save()

    # ---- メモ -------------------------------------------------------------

    def live_notes(self) -> list[Note]:
        return [n for n in self.notes if not n.deleted]

    def trashed_notes(self) -> list[Note]:
        return [n for n in self.notes if n.deleted]

    def get(self, note_id: str) -> Note | None:
        for n in self.notes:
            if n.id == note_id:
                return n
        return None

    def add_note(self, **fields) -> Note:
        note = Note(**fields)
        if note.category and note.category not in self.categories:
            self.categories.append(note.category)
        self.notes.append(note)
        self.dirty = True
        return note

    def touch(self, note: Note) -> None:
        note.updated = now_iso()
        if note.category and note.category not in self.categories:
            self.categories.append(note.category)
        self.dirty = True

    def trash(self, note: Note) -> None:
        note.deleted = now_iso()
        self.dirty = True

    def restore(self, note: Note) -> None:
        note.deleted = ""
        if note.category and note.category not in self.categories:
            self.categories.append(note.category)
        self.dirty = True

    def purge(self, note: Note) -> None:
        self.notes = [n for n in self.notes if n.id != note.id]
        self.dirty = True

    def empty_trash(self) -> int:
        before = len(self.notes)
        self.notes = [n for n in self.notes if not n.deleted]
        self.dirty = True
        return before - len(self.notes)

    # ---- カテゴリ・案件 ---------------------------------------------------

    def add_category(self, name: str) -> None:
        name = name.strip()
        if not name or name in self.categories:
            raise ValueError("カテゴリ名が空か、すでにあります")
        self.categories.append(name)
        self.dirty = True

    def rename_category(self, old: str, new: str) -> None:
        new = new.strip()
        if not new or (new in self.categories and new != old):
            raise ValueError("カテゴリ名が空か、すでにあります")
        self.categories = [new if c == old else c for c in self.categories]
        for n in self.notes:
            if n.category == old:
                n.category = new
        self.dirty = True

    def remove_category(self, name: str) -> int:
        """カテゴリを消し、中のメモは「未分類」に移す。移した数を返す。"""
        moved = 0
        for n in self.notes:
            if n.category == name:
                n.category = UNCATEGORIZED
                moved += 1
        self.categories = [c for c in self.categories if c != name]
        if moved and UNCATEGORIZED not in self.categories:
            self.categories.append(UNCATEGORIZED)
        self.dirty = True
        return moved

    def move_category(self, name: str, new_index: int) -> None:
        self.categories.remove(name)
        self.categories.insert(new_index, name)
        self.dirty = True

    def projects(self) -> list[str]:
        return sorted({n.project for n in self.live_notes() if n.project})

    def rename_project(self, old: str, new: str) -> int:
        count = 0
        for n in self.notes:
            if n.project == old:
                n.project = new.strip()
                count += 1
        self.dirty = True
        return count
