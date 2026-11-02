"""メモの保管庫。中身は 1 つの JSON を丸ごと暗号化して 1 ファイルに置く。

書き込みは一時ファイル → os.replace で入れ替える。入れ替える前の版は .bak1〜.bakN に回す。

外での書き換え（OneDrive で 2 台から使う等）に備え、最後に読み書きしたファイルの印と中身（base）を覚えておく。
保存の前にファイルが変わっていたら上書きせず、base・手元・ファイルの 3 つでメモ単位に合流する（merge_from_disk）。
両方で同じメモを変えていたら、ファイルの方を採り、手元の方は「（競合）」の別のメモとして残す。どちらも消さない。
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import crypto

FORMAT_VERSION = 2  # 2: メモの履歴（history）を足した。古い版は history を黙って落とすので開かせない
HISTORY_INTERVAL = timedelta(minutes=10)  # 続けて書いているあいだは、この間隔で 1 版だけ残す
HISTORY_LIMIT = 30  # 1 つのメモに残す版の数
BACKUP_GENERATIONS = 5
UNCATEGORIZED = "未分類"
SECRET_TITLE = "(シークレット)"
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
    # 縦書きで表示する。形式の版は上げない（古い版は読み捨てるだけで開ける。古い版で保存すると印が消える）
    vertical: bool = False
    created: str = field(default_factory=now_iso)
    updated: str = field(default_factory=now_iso)
    deleted: str = ""  # 空でなければゴミ箱の中（削除した時刻）
    history: list = field(default_factory=list)  # 前の版 [{"at", "title", "body"}]（古い順）

    @classmethod
    def from_dict(cls, d: dict) -> "Note":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)

    def content(self) -> dict:
        """合流で比べる中身（履歴は除く）。"""
        d = asdict(self)
        d.pop("history")
        return d

    def assign(self, content: dict, history: list) -> None:
        """同じ Note のまま中身を入れ替える（画面が持っている参照を切らないため）。"""
        for k, v in content.items():
            setattr(self, k, v)
        self.history = history

    @property
    def display_title(self) -> str:
        """一覧・確認・複製の名前に使う。タイトルが空なら本文の 1 行目だが、シークレットは本文を出さない
        （1 行目がパスワードそのものでもおかしくない。複製の名前や確認の画面に出ていた、2026-11-02）。"""
        if self.title.strip():
            return self.title.strip()
        if self.secret:
            return SECRET_TITLE
        for line in self.body.splitlines():
            if line.strip():
                return line.strip()[:60]
        return "(無題)"


class VaultReplaced(Exception):
    """ファイルが手元の鍵では読めない形に置き換わった（別の場所でパスワードを変えた等）。上書きしない。"""


@dataclass
class MergeResult:
    changed_ids: set = field(default_factory=set)  # ファイルの方の中身を採った・消えたメモ
    removed_ids: set = field(default_factory=set)
    conflicts: list = field(default_factory=list)  # 競合として残した手元の版（Note）


def _merge_history(*lists: list) -> list:
    seen = {}
    for lst in lists:
        for h in lst or []:
            seen[(h.get("at"), h.get("title"), h.get("body"))] = h
    return sorted(seen.values(), key=lambda h: h.get("at", ""))[-HISTORY_LIMIT:]


class Vault:
    def __init__(self, path: Path, key: bytes, params: crypto.KdfParams, data: dict):
        self.path = Path(path)
        self.key = key
        self.params = params
        self.categories: list[str] = list(data.get("categories") or [])
        self.notes: list[Note] = [Note.from_dict(n) for n in data.get("notes", [])]
        self.settings: dict = dict(data.get("settings") or {})
        self.dirty = False
        self._base: dict[str, dict] = {}  # 最後に読み書きした時点の各メモの中身（合流の基準・履歴の元）
        self._base_history: dict[str, list] = {}
        self._sig: tuple | None = None  # 最後に読み書きしたファイルの (大きさ, 更新時刻, sha256)
        self._snapshot()

    def _snapshot(self) -> None:
        self._base = {n.id: n.content() for n in self.notes}
        self._base_history = {n.id: copy.deepcopy(n.history) for n in self.notes}

    def _record_sig(self, blob: bytes) -> None:
        st = self.path.stat()
        self._sig = (st.st_size, st.st_mtime_ns, hashlib.sha256(blob).hexdigest())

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
        data = cls._decode(blob, key)
        v = cls(path, key, params, data)
        v._record_sig(blob)
        return v

    @staticmethod
    def _decode(blob: bytes, key: bytes) -> dict:
        data = json.loads(crypto.decrypt(blob, key).decode("utf-8"))
        if data.get("version", 1) > FORMAT_VERSION:
            raise ValueError("新しい版の MesserText で作られた保管庫です。MesserText を新しくしてください")
        return data

    # ---- 外での書き換え ---------------------------------------------------

    def disk_changed(self) -> bool:
        """最後に読み書きしてから、ファイルが外で書き換えられたか。"""
        try:
            st = self.path.stat()
        except FileNotFoundError:
            return False  # 消えたなら、次の保存で作り直す
        if self._sig and (st.st_size, st.st_mtime_ns) == self._sig[:2]:
            return False
        blob = self.path.read_bytes()
        return self._sig is None or hashlib.sha256(blob).hexdigest() != self._sig[2]

    def merge_from_disk(self) -> MergeResult:
        """ファイルの中身を、手元の変更を残したまま取り込む。"""
        blob = self.path.read_bytes()
        try:
            if crypto.read_params(blob) != self.params:
                raise crypto.WrongPassword("鍵の設定が違う")
            data = self._decode(blob, self.key)
        except (crypto.WrongPassword, crypto.NotAVault) as exc:
            raise VaultReplaced("保管庫が別の場所でパスワードを変えられたか、置き換えられました") from exc

        remote = {d["id"]: Note.from_dict(d) for d in data.get("notes", [])}
        local = {n.id: n for n in self.notes}
        base = self._base
        result = MergeResult()
        merged: list[Note] = []
        order = list(remote) + [i for i in local if i not in remote]
        for nid in order:
            b = base.get(nid)
            ln = local.get(nid)
            rn = remote.get(nid)
            lc = ln.content() if ln else None
            rc = rn.content() if rn else None
            hist = _merge_history(ln.history if ln else [], rn.history if rn else [])
            if lc == rc:
                pick = "local" if lc is not None else None
            elif rc == b:  # 外では変わっていない → 手元（手元で消したなら消す）
                pick = "local" if lc is not None else None
            elif lc == b:  # 手元では変わっていない → 外（外で消したなら消す）
                pick = "remote" if rc is not None else None
            elif lc is None:
                pick = "remote"  # 手元で完全に消したが、外で書き換えられた → 残す
            elif rc is None:
                pick = "local"  # 外で完全に消したが、手元で書き換えた → 残す
            else:
                pick = "remote"
                stamp = datetime.now().strftime("%m/%d %H:%M")
                mine = Note.from_dict(lc)
                mine.id = uuid.uuid4().hex
                mine.title = f"{ln.display_title}（競合 {stamp}）"
                mine.history = []
                result.conflicts.append(mine)
            if pick is None:
                if ln is not None:
                    result.removed_ids.add(nid)
                continue
            if pick == "remote":
                if ln is not None:
                    ln.assign(rc, hist)
                    merged.append(ln)
                else:
                    rn.history = hist
                    merged.append(rn)
                result.changed_ids.add(nid)
            else:
                ln.history = hist
                merged.append(ln)
        merged.extend(result.conflicts)
        self.notes = merged
        remote_cats = list(data.get("categories") or [])
        self.categories = remote_cats + [c for c in self.categories if c not in remote_cats]
        # 合流した結果がファイルと同じなら、保存は要らない
        self._base = {i: n.content() for i, n in remote.items()}
        self._base_history = {i: copy.deepcopy(n.history) for i, n in remote.items()}
        self._record_sig(blob)
        self.dirty = (
            {n.id: n.content() for n in self.notes} != self._base
            or self.categories != remote_cats
            or any(n.history != self._base_history.get(n.id) for n in self.notes)
        )
        return result

    # ---- 保存 -------------------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "version": FORMAT_VERSION,
            "categories": self.categories,
            "notes": [asdict(n) for n in self.notes],
            "settings": self.settings,
        }

    def save(self) -> MergeResult | None:
        """保存する。外で書き換えられていたら、先に合流して結果を返す（無ければ None）。"""
        merged = None
        if self._sig is not None and self.disk_changed():
            merged = self.merge_from_disk()
        self._record_history()
        self._write()
        return merged

    def save_as(self, path: Path) -> None:
        """今の中身を別のファイルに書く（置き換えられた保管庫を上書きしないときの逃がし先）。"""
        plaintext = json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))
        Path(path).write_bytes(crypto.encrypt(plaintext.encode("utf-8"), self.key, self.params))

    def _write(self) -> None:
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
        self._record_sig(blob)
        self._snapshot()
        self.dirty = False

    # ---- 履歴 -------------------------------------------------------------

    def _record_history(self, now: datetime | None = None) -> None:
        """題か本文が変わったメモについて、前の版（base）を履歴に残す。続けて書いているあいだは間引く。"""
        now = now or datetime.now()
        for n in self.notes:
            b = self._base.get(n.id)
            if not b or (b["title"], b["body"]) == (n.title, n.body):
                continue
            if n.history:
                try:
                    last = datetime.fromisoformat(n.history[-1]["at"])
                except (KeyError, ValueError):
                    last = datetime.min
                if now - last < HISTORY_INTERVAL:
                    continue
            self._push_history(n, b["updated"], b["title"], b["body"])

    @staticmethod
    def _push_history(n: Note, at: str, title: str, body: str) -> None:
        if n.history and (n.history[-1].get("title"), n.history[-1].get("body")) == (title, body):
            return
        n.history.append({"at": at, "title": title, "body": body})
        del n.history[:-HISTORY_LIMIT]

    def restore_version(self, n: Note, version: dict) -> None:
        """履歴の版に戻す。いまの中身は履歴に残すので、戻したこと自体も取り消せる。"""
        self._push_history(n, n.updated, n.title, n.body)
        n.title = version.get("title", "")
        n.body = version.get("body", "")
        # base は合流の基準なので触らない。次の保存で base の版をもう一度積もうとしても、
        # 直前に積んだものと同じなら _push_history が重ねない
        self.touch(n)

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
