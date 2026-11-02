"""同じ保管庫を 2 つの MesserText で同時に開かせない。

保管庫の横に <名前>.lock を作り、その先頭 1 バイトに OS のロックを掛けて、開いているあいだ持ち続ける。
プロセスが落ちれば OS がロックを外すので、残った .lock ファイルが邪魔をすることはない。
2 つ目が書くと、後から保存した方が丸ごと上書きして前の変更が消えていた（2026-11-02）。

OneDrive などで別の PC から書き換えられるのはこれでは防げない。そちらは Vault.disk_changed / merge_from_disk で合流する。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


class VaultBusy(Exception):
    """別の MesserText がこの保管庫を開いている。"""


def lock_path(vault_path: Path) -> Path:
    return Path(vault_path).with_name(Path(vault_path).name + ".lock")


class VaultLock:
    def __init__(self, vault_path: Path):
        self.path = lock_path(vault_path)
        self._f = None

    @property
    def held(self) -> bool:
        return self._f is not None

    def acquire(self) -> None:
        if self._f is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.path, "a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:  # pragma: no cover
                import fcntl

                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            f.close()
            raise VaultBusy("この保管庫は別の MesserText で開いています") from exc
        # 誰が持っているかの手がかり（ロックしていない 2 バイト目以降に書く）
        try:
            f.seek(1)
            f.truncate()
            f.write(f" pid={os.getpid()}\n".encode("ascii"))
            f.flush()
        except OSError:
            pass
        self._f = f

    def release(self) -> None:
        if self._f is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                self._f.seek(0)
                msvcrt.locking(self._f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        self._f.close()
        self._f = None
