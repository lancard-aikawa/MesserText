import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from messertext import crypto, dpapi, search, textops
from messertext.config import Config
from messertext.store import UNCATEGORIZED, Vault
from messertext.textops import FindOptions


class FastKdf(unittest.TestCase):
    """テストでは scrypt を軽くする。"""

    def setUp(self):
        fast = classmethod(lambda cls: cls(salt=os.urandom(16), log2_n=10))
        patcher = mock.patch.object(crypto.KdfParams, "new", fast)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)


class CryptoTest(unittest.TestCase):
    def test_roundtrip_and_wrong_key(self):
        params = crypto.KdfParams(salt=b"s" * 16, log2_n=10)
        key = crypto.derive_key("pw", params)
        blob = crypto.encrypt("秘密".encode(), key, params)
        self.assertEqual(crypto.decrypt(blob, key).decode(), "秘密")
        self.assertNotIn("秘密".encode(), blob)
        with self.assertRaises(crypto.WrongPassword):
            crypto.decrypt(blob, crypto.derive_key("bad", params))

    def test_tampered_header_is_rejected(self):
        params = crypto.KdfParams(salt=b"s" * 16, log2_n=10)
        key = crypto.derive_key("pw", params)
        blob = bytearray(crypto.encrypt(b"x", key, params))
        blob[len(crypto.MAGIC)] ^= 1  # log2_n を書き換える（AAD なので検出される）
        with self.assertRaises(crypto.WrongPassword):
            crypto.decrypt(bytes(blob), key)

    def test_out_of_range_kdf_params_are_rejected_before_deriving(self):
        # 細工したヘッダの値で scrypt を回すと固まる・メモリを使い切る（2026-11-02）
        good = crypto.encrypt(b"x", b"k" * 32, crypto.KdfParams(salt=b"s" * 16, log2_n=10))
        off = len(crypto.MAGIC)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "v.messer"
            # 20/8 は 1GiB で上限を超える。9 は下限より下
            for log2_n, r, p in ((40, 8, 1), (255, 8, 1), (9, 8, 1), (20, 8, 1), (16, 0, 1), (16, 200, 1), (16, 8, 50)):
                blob = bytearray(good)
                blob[off:off + 3] = bytes((log2_n, r, p))
                path.write_bytes(bytes(blob))
                with self.subTest(log2_n=log2_n, r=r, p=p), mock.patch.object(crypto, "derive_key") as derive:
                    with self.assertRaises(crypto.NotAVault):
                        Vault.open(path, "pw")
                    derive.assert_not_called()
        self.assertEqual(crypto.read_params(good).log2_n, 10)
        self.assertEqual(crypto.read_params(
            crypto.encrypt(b"x", b"k" * 32, crypto.KdfParams.new())).log2_n, crypto.DEFAULT_LOG2_N)

    def test_not_a_vault(self):
        with self.assertRaises(crypto.NotAVault):
            crypto.read_params(b"hello world, this is plain text....")


class VaultTest(FastKdf):
    def test_create_open_and_backups(self):
        path = self.dir / "v.messer"
        v = Vault.create(path, "pass")
        v.add_note(title="AWS", body="key=abc", category="シークレット", project="案件A", secret=True)
        v.save()
        v.add_note(title="2つめ")
        v.save()
        self.assertTrue((self.dir / "v.messer.bak1").exists())
        self.assertTrue((self.dir / "v.messer.bak2").exists())
        self.assertNotIn(b"key=abc", path.read_bytes())

        v2 = Vault.open(path, "pass")
        self.assertEqual(len(v2.notes), 2)
        self.assertEqual(v2.notes[0].project, "案件A")
        self.assertTrue(v2.notes[0].secret)
        with self.assertRaises(crypto.WrongPassword):
            Vault.open(path, "nope")
        # 鍵だけでも開ける（DPAPI で記憶した場合の経路）
        self.assertEqual(len(Vault.open_with_key(path, v2.key).notes), 2)

    def test_backup_generations_are_capped(self):
        path = self.dir / "v.messer"
        v = Vault.create(path, "pass")
        for i in range(10):
            v.add_note(title=str(i))
            v.save()
        baks = sorted(p.name for p in self.dir.glob("v.messer.bak*"))
        self.assertEqual(len(baks), 5)

    def test_change_password(self):
        path = self.dir / "v.messer"
        v = Vault.create(path, "old")
        v.add_note(body="x")
        v.change_password("new")
        self.assertEqual(len(Vault.open(path, "new").notes), 1)
        with self.assertRaises(crypto.WrongPassword):
            Vault.open(path, "old")

    def test_categories(self):
        v = Vault.create(self.dir / "v.messer", "p")
        n = v.add_note(category="メモ")
        v.rename_category("メモ", "雑記")
        self.assertEqual(n.category, "雑記")
        self.assertIn("雑記", v.categories)
        with self.assertRaises(ValueError):
            v.add_category("雑記")
        moved = v.remove_category("雑記")
        self.assertEqual(moved, 1)
        self.assertEqual(n.category, UNCATEGORIZED)
        self.assertIn(UNCATEGORIZED, v.categories)

    def test_trash(self):
        v = Vault.create(self.dir / "v.messer", "p")
        a = v.add_note(title="a")
        v.add_note(title="b")
        v.trash(a)
        self.assertEqual([n.title for n in v.live_notes()], ["b"])
        v.restore(a)
        self.assertEqual(len(v.live_notes()), 2)
        v.trash(a)
        self.assertEqual(v.empty_trash(), 1)
        self.assertEqual(len(v.notes), 1)

    def test_unknown_fields_are_ignored(self):
        path = self.dir / "v.messer"
        v = Vault.create(path, "p")
        data = v.to_dict()
        data["notes"] = [{"id": "1", "title": "t", "future_field": 1}]
        blob = crypto.encrypt(json.dumps(data).encode(), v.key, v.params)
        path.write_bytes(blob)
        self.assertEqual(Vault.open(path, "p").notes[0].title, "t")


class SearchTest(unittest.TestCase):
    def setUp(self):
        from messertext.store import Note

        self.notes = [
            Note(title="サーバ一覧", body="本番 db01 旧サーバは廃止", category="メモ", project="案件A", date="2026-10-01"),
            Note(title="API キー", body="ＡＢＣ-123 secret", category="シークレット", project="案件B",
                 date="2026-09-15", secret=True),
            Note(title="議事録", body="東京 駅で打ち合わせ", category="作業ログ", project="", date="2026-10-20",
                 pinned=True),
        ]

    def titles(self, **kw):
        return [h.note.title for h in search.apply(self.notes, search.Filter(**kw))]

    def test_parse(self):
        q = search.parse_query('りんご　みかん -ぶどう "東京 駅" a OR b')
        self.assertEqual(q.groups, [["りんご"], ["みかん"], ["東京 駅"], ["a", "b"]])
        self.assertEqual(q.excludes, ["ぶどう"])

    def test_and_or_not(self):
        self.assertEqual(self.titles(text="サーバ 廃止"), ["サーバ一覧"])
        self.assertEqual(self.titles(text="サーバ -旧"), [])
        self.assertEqual(set(self.titles(text="db01 OR 打ち合わせ")), {"サーバ一覧", "議事録"})
        self.assertEqual(self.titles(text='"東京 駅"'), ["議事録"])

    def test_width_and_case_insensitive(self):
        self.assertEqual(self.titles(text="abc-123"), ["API キー"])
        self.assertEqual(self.titles(text="SECRET"), ["API キー"])

    def test_filters_combine(self):
        self.assertEqual(self.titles(category="メモ"), ["サーバ一覧"])
        self.assertEqual(self.titles(projects={"案件A", "案件B"}, months={"2026-10"}), ["サーバ一覧"])
        self.assertEqual(self.titles(projects={search.NO_PROJECT}), ["議事録"])
        self.assertEqual(self.titles(date_from="2026-09-01", date_to="2026-09-30"), ["API キー"])
        self.assertEqual(self.titles(secret_only=True), ["API キー"])
        self.assertEqual(self.titles(text="案件A", search_in=("title", "body")), [])
        self.assertEqual(self.titles(text="案件A"), ["サーバ一覧"])

    def test_secret_without_title_never_shows_body(self):
        # 題の無いシークレットの本文 1 行目が、複製の名前や確認の画面に出ていた（2026-11-02）
        from messertext.store import SECRET_TITLE, Note

        n = Note(body="hunter2\n2 行目", secret=True)
        self.assertEqual(n.display_title, SECRET_TITLE)
        self.assertEqual(Note(body="hunter2", secret=False).display_title, "hunter2")
        self.assertEqual(Note(title="AWS", body="hunter2", secret=True).display_title, "AWS")

    def test_sort_pinned_then_date(self):
        self.assertEqual(self.titles(), ["議事録", "サーバ一覧", "API キー"])

    def test_snippet_masks_secret(self):
        hits = search.apply(self.notes, search.Filter(text="secret"))
        self.assertEqual(hits[0].snippet, search.SECRET_MASK)
        hits = search.apply(self.notes, search.Filter(text="廃止"))
        self.assertIn("廃止", hits[0].snippet)
        self.assertEqual(hits[0].match_count, 1)


class TextOpsTest(unittest.TestCase):
    def test_find_options(self):
        t = "Cat cat concat CAT"
        self.assertEqual(len(textops.find_all(t, FindOptions("cat"))), 4)
        self.assertEqual(len(textops.find_all(t, FindOptions("cat", case=True))), 2)
        self.assertEqual(textops.find_all(t, FindOptions("cat", word=True)), [(0, 3), (4, 7), (15, 18)])
        self.assertEqual(len(textops.find_all("a1 b22 c333", FindOptions(r"\d+", regex=True))), 3)

    def test_word_boundary_with_japanese(self):
        # 日本語に挟まれた英単語も「単語」として見つける
        self.assertEqual(len(textops.find_all("鍵はkeyです keys", FindOptions("key", word=True))), 1)

    def test_replace(self):
        self.assertEqual(textops.replace_all("a.b.c", FindOptions("."), "-"), ("a-b-c", 2))
        self.assertEqual(
            textops.replace_all("2026-10-26", FindOptions(r"(\d+)-(\d+)-(\d+)", regex=True), r"\3/\2/\1"),
            ("26/10/2026", 1),
        )
        opts = FindOptions(r"(\w+)@", regex=True)
        self.assertEqual(textops.expand_replacement(opts, "bob@", r"<\1>"), "<bob>")
        self.assertEqual(textops.expand_replacement(FindOptions("x"), "x", r"\1"), r"\1")

    def test_bad_regex_raises(self):
        import re

        with self.assertRaises(re.error):
            textops.find_all("x", FindOptions("(", regex=True))

    def test_whitespace_marks(self):
        m = textops.whitespace_marks
        self.assertEqual(m("a　b"), [(1, "zenkaku", False)])
        self.assertEqual(m("a\tb"), [(1, "tab", False)])
        self.assertEqual(m("a b"), [])  # 文中の半角スペースには付けない
        self.assertEqual(m("ab  "), [(2, "space", True), (3, "space", True)])
        self.assertEqual(m("pw　"), [(2, "zenkaku", True)])
        self.assertEqual(m(""), [])

    def test_utf16(self):
        t = "a😀b😀c"
        self.assertEqual(textops.to_utf16(t, [0, 1, 2, 3, 4]), [0, 1, 3, 4, 6])
        for i in range(len(t) + 1):
            self.assertEqual(textops.from_utf16(t, textops.to_utf16(t, [i])[0]), i)


@unittest.skipUnless(dpapi.available(), "Windows のみ")
class UrlTest(unittest.TestCase):
    def urls(self, text):
        return [text[a:b] for a, b in textops.find_urls(text)]

    def test_find_urls(self):
        for text, want in (
            ("詳しくはhttps://example.com/a?b=1&c=%E3%81%82#x。次", ["https://example.com/a?b=1&c=%E3%81%82#x"]),
            ("「http://localhost:8080/」を見る", ["http://localhost:8080/"]),
            ("See https://example.com/a. Or HTTPS://EXAMPLE.COM, ok", ["https://example.com/a", "HTTPS://EXAMPLE.COM"]),
            ("[題](https://example.com/x)", ["https://example.com/x"]),
            ("https://example.com/a_(b) と (https://example.com/c)", ["https://example.com/a_(b)", "https://example.com/c"]),
            ("<https://a.jp>\nhttps://b.jp", ["https://a.jp", "https://b.jp"]),
            ("https:// http file:///C:/x javascript:alert(1) ftp://a.jp xhttps://a.jp", []),
        ):
            with self.subTest(text):
                self.assertEqual(self.urls(text), want)


class DpapiTest(unittest.TestCase):
    def test_roundtrip(self):
        wrapped = dpapi.protect(b"\x00key\xff" * 4)
        self.assertNotEqual(wrapped, b"\x00key\xff" * 4)
        self.assertEqual(dpapi.unprotect(wrapped), b"\x00key\xff" * 4)

    def test_config_remember(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Config(Path(d) / "config.json")
            vp = Path(d) / "v.messer"
            cfg.remember_key(vp, b"k" * 32)
            self.assertEqual(Config(Path(d) / "config.json").recall_key(vp), b"k" * 32)
            self.assertNotIn("kkkk", (Path(d) / "config.json").read_text(encoding="utf-8"))
            cfg.forget_key(vp)
            self.assertIsNone(cfg.recall_key(vp))


if __name__ == "__main__":
    unittest.main()
