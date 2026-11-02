"""データを失わないための仕組み: 外での書き換えの合流・置き換えの検知・履歴・二重に開かせないロック。"""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from messertext import crypto
from messertext.instance import VaultBusy, VaultLock
from messertext.store import HISTORY_LIMIT, Vault, VaultReplaced


class Base(unittest.TestCase):
    def setUp(self):
        fast = classmethod(lambda cls: cls(salt=os.urandom(16), log2_n=10))
        p = mock.patch.object(crypto.KdfParams, "new", fast)
        p.start()
        self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "v.messer"

    def two_sides(self):
        """同じ保管庫を開いた 2 台（here / there）。"""
        v = Vault.create(self.path, "pw")
        a = v.add_note(title="A", body="a0")
        b = v.add_note(title="B", body="b0")
        v.save()
        time.sleep(0.01)
        return Vault.open(self.path, "pw"), Vault.open(self.path, "pw"), a.id, b.id

    @staticmethod
    def by_title(v):
        return {n.title: n for n in v.notes}


class MergeTest(Base):
    def test_different_notes_are_both_kept(self):
        here, there, a, b = self.two_sides()
        there.get(b).body = "b-there"
        there.touch(there.get(b))
        there.save()
        here.get(a).body = "a-here"
        here.touch(here.get(a))
        merged = here.save()  # 上書きせずに合流する
        self.assertIsNotNone(merged)
        self.assertEqual(merged.conflicts, [])
        final = Vault.open(self.path, "pw")
        self.assertEqual(final.get(a).body, "a-here")
        self.assertEqual(final.get(b).body, "b-there")

    def test_same_note_keeps_both_versions(self):
        here, there, a, _ = self.two_sides()
        there.get(a).body = "a-there"
        there.touch(there.get(a))
        there.save()
        here.get(a).body = "a-here"
        here.touch(here.get(a))
        merged = here.save()
        self.assertEqual(len(merged.conflicts), 1)
        final = Vault.open(self.path, "pw")
        bodies = sorted(n.body for n in final.notes if n.title.startswith("A"))
        self.assertEqual(bodies, ["a-here", "a-there"])
        self.assertEqual(final.get(a).body, "a-there")
        conflict = next(n for n in final.notes if "競合" in n.title)
        self.assertEqual(conflict.body, "a-here")

    def test_deletions(self):
        here, there, a, b = self.two_sides()
        there.purge(there.get(b))  # 外で完全に消した（手元は触っていない）
        there.save()
        here.purge(here.get(a))  # 手元で完全に消した（外は触っていない）
        here.save()
        final = Vault.open(self.path, "pw")
        self.assertIsNone(final.get(a))  # 生き返らない
        self.assertIsNone(final.get(b))

    def test_edit_beats_remote_deletion(self):
        here, there, a, _ = self.two_sides()
        there.purge(there.get(a))
        there.save()
        here.get(a).body = "keep me"
        here.touch(here.get(a))
        here.save()
        self.assertEqual(Vault.open(self.path, "pw").get(a).body, "keep me")

    def test_note_object_is_updated_in_place(self):
        # 画面は Note の参照を持っているので、合流で別の物に差し替えない
        here, there, a, _ = self.two_sides()
        ref = here.get(a)
        there.get(a).body = "new"
        there.touch(there.get(a))
        there.save()
        self.assertTrue(here.disk_changed())
        res = here.merge_from_disk()
        self.assertIn(a, res.changed_ids)
        self.assertIs(here.get(a), ref)
        self.assertEqual(ref.body, "new")
        self.assertFalse(here.dirty)
        self.assertFalse(here.disk_changed())

    def test_password_changed_elsewhere_is_not_overwritten(self):
        here, there, a, _ = self.two_sides()
        there.change_password("other")
        here.get(a).body = "mine"
        here.touch(here.get(a))
        with self.assertRaises(VaultReplaced):
            here.save()
        Vault.open(self.path, "other")  # 置き換わった方はそのまま残っている
        out = self.dir / "escape.messer"
        here.save_as(out)
        self.assertEqual(Vault.open(out, "pw").get(a).body, "mine")

    def test_own_save_is_not_an_external_change(self):
        v = Vault.create(self.path, "pw")
        v.add_note(title="x")
        v.save()
        self.assertFalse(v.disk_changed())


class HistoryTest(Base):
    def test_previous_version_is_kept_and_thinned(self):
        v = Vault.create(self.path, "pw")
        n = v.add_note(title="t", body="v1")
        v.save()
        t0 = datetime.now()
        n.body = "v2"
        v.touch(n)
        v._record_history(t0)
        v._write()
        self.assertEqual([h["body"] for h in n.history], ["v1"])
        n.body = "v3"  # 10 分たっていない → 積まない
        v.touch(n)
        v._record_history(t0 + timedelta(minutes=3))
        v._write()
        self.assertEqual([h["body"] for h in n.history], ["v1"])
        n.body = "v4"
        v.touch(n)
        v._record_history(t0 + timedelta(minutes=11))
        v._write()
        self.assertEqual([h["body"] for h in n.history], ["v1", "v3"])
        self.assertEqual(Vault.open(self.path, "pw").get(n.id).history, n.history)

    def test_limit(self):
        v = Vault.create(self.path, "pw")
        n = v.add_note(body="0")
        v.save()
        t = datetime.now()
        for i in range(1, HISTORY_LIMIT + 10):
            n.body = str(i)
            v.touch(n)
            v._record_history(t + timedelta(minutes=11 * i))
            v._write()
        self.assertEqual(len(n.history), HISTORY_LIMIT)

    def test_restore_keeps_current_in_history(self):
        v = Vault.create(self.path, "pw")
        n = v.add_note(body="old")
        v.save()
        n.body = "new"
        v.touch(n)
        v.save()
        old = n.history[-1]
        v.restore_version(n, old)
        v.save()
        self.assertEqual(n.body, "old")
        self.assertEqual([h["body"] for h in n.history], ["old", "new"])

    def test_v1_vault_still_opens(self):
        v = Vault.create(self.path, "pw")
        data = {"version": 1, "categories": ["メモ"], "notes": [{"id": "1", "title": "t", "body": "b"}]}
        self.path.write_bytes(crypto.encrypt(json.dumps(data).encode(), v.key, v.params))
        n = Vault.open(self.path, "pw").get("1")
        self.assertEqual((n.body, n.history), ("b", []))


class LockTest(Base):
    def test_second_lock_is_refused_until_released(self):
        a = VaultLock(self.path)
        b = VaultLock(self.path)
        a.acquire()
        with self.assertRaises(VaultBusy):
            b.acquire()
        a.release()
        b.acquire()
        b.release()


@unittest.skipUnless(os.name == "nt", "Windows only")
class PipeOwnerTest(unittest.TestCase):
    def test_owner_user_is_compared(self):
        """2 つ目の起動は、パイプの持ち主が同じユーザーかを SID で確かめる（セッションだけでは runas の別ユーザーを通す）"""
        import subprocess
        import sys

        from messertext.app import _process_user_sid

        me = _process_user_sid(os.getpid())
        self.assertTrue(me and me.startswith("S-1-"))
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        try:
            self.assertEqual(_process_user_sid(child.pid), me)
        finally:
            child.kill()
            child.wait()
        self.assertNotEqual(_process_user_sid(4), me)  # System のプロセスは別のユーザー（または開けない）


if __name__ == "__main__":
    unittest.main()
