"""画面を実際に組んで、ひととおり操作する。本物の %APPDATA% は使わない。"""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from messertext import crypto
from messertext.config import Config
from messertext.store import Vault
from messertext.ui.main_window import TAB_TRASH, MainWindow
from messertext.ui.style import STYLESHEET

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(STYLESHEET)


class UiTest(unittest.TestCase):
    def setUp(self):
        fast = classmethod(lambda cls: cls(salt=os.urandom(16), log2_n=10))
        p = mock.patch.object(crypto.KdfParams, "new", fast)
        p.start()
        self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.cfg = Config(self.dir / "config.json")
        self.vpath = self.dir / "v.messer"

    def make_window(self) -> MainWindow:
        w = MainWindow(self.cfg, self.vpath)
        self.addCleanup(w.close)
        return w

    def create(self, w: MainWindow, password="pass1234"):
        self.assertEqual(w.gate.mode, "create")
        w.gate.password.setText(password)
        w.gate.confirm.setText(password)
        w.gate.remember.setChecked(False)
        w.gate.submit_btn.click()
        self.assertIs(w.stack.currentWidget(), w.work)

    def add(self, w: MainWindow, title, body, project="", tab=None):
        if tab is not None:
            w.tabs.setCurrentIndex(tab)
        w.new_btn.click()
        w.title_edit.setText(title)
        w.title_edit.textEdited.emit(title)
        w.editor.setPlainText(body)
        if project:
            w.proj_combo.setEditText(project)
        return w.current

    def test_full_flow(self):
        w = self.make_window()
        self.create(w)
        a = self.add(w, "サーバ", "db01 password=hunter2\n旧サーバ", project="案件A", tab=1)
        self.add(w, "API", "token abc", project="案件B", tab=2)
        self.add(w, "議事録", "東京駅", tab=3)
        self.assertEqual(a.category, "メモ")
        self.assertEqual(a.project, "案件A")
        w.save_now()
        self.assertFalse(w.vault.dirty)
        self.assertNotIn(b"hunter2", self.vpath.read_bytes())

        # 検索: 一覧に日付・カテゴリ・案件が出る
        w.tabs.setCurrentIndex(0)
        w.search_edit.setText("hunter2")
        self.assertEqual(w.model.rowCount(), 1)
        row = [w.model.data(w.model.index(0, c)) for c in range(6)]
        self.assertEqual(row[1:5], [a.date, "メモ", "案件A", "サーバ"])
        self.assertIn("hunter2", row[5])
        self.assertIs(w.current, a)

        # 案件の複数選択
        w.search_edit.clear()
        w._rebuild_side_lists()
        for i in range(w.project_list.count()):
            it = w.project_list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) in ("案件A", "案件B"):
                it.setCheckState(Qt.CheckState.Checked)
        self.assertEqual(w.model.rowCount(), 2)
        w.clear_filters()
        self.assertEqual(w.model.rowCount(), 3)

        # エディタの検索・置換（すべて置換は 1 回の Ctrl+Z で戻る）
        w.table.selectRow(w.model.row_of(a.id))
        w._open_find(replace=True)
        w.findbar.find_edit.setText("サーバ")
        self.assertEqual(w.findbar.count_label.text(), "1 / 1 件")
        w.findbar.replace_edit.setText("server")
        w.findbar.replace_all()
        self.assertEqual(a.body, "db01 password=hunter2\n旧server")
        w.editor.undo()
        self.assertEqual(a.body, "db01 password=hunter2\n旧サーバ")

        # シークレットは伏せて開く
        w.secret_box.setChecked(True)
        w._load_note(a)
        self.assertIs(w.body_stack.currentWidget(), w.cover)
        w.reveal()
        self.assertIs(w.body_stack.currentWidget(), w.editor)

        # ゴミ箱
        w.trash_current()
        self.assertEqual(len(w.vault.live_notes()), 2)
        for i in range(w.tabs.count()):
            if w.tabs.tabData(i) == TAB_TRASH:
                w.tabs.setCurrentIndex(i)
        self.assertEqual(w.model.rowCount(), 1)

        # ロックと解除
        w.lock()
        self.assertIsNone(w.vault)
        self.assertTrue(w.gate.locked)
        w.gate.password.setText("wrong")
        w.gate.submit_btn.click()
        self.assertIn("違います", w.gate.error.text())
        w.gate.password.setText("pass1234")
        w.gate.submit_btn.click()
        self.assertEqual(len(w.vault.notes), 3)

        # 保存したものを開き直せる
        w.save_now()
        self.assertEqual(len(Vault.open(self.vpath, "pass1234").notes), 3)

    def test_vault_option_does_not_change_saved_path(self):
        # --vault で開いた保管庫を設定に書くと、次の通常起動でそちらが開いてしまう（2026-10-26）
        self.cfg["vault_path"] = "C:/keep/me.messer"
        self.cfg.save()
        w =MainWindow(self.cfg, self.vpath, remember_path=False)
        self.addCleanup(w.close)
        self.create(w)
        self.assertEqual(Config(self.dir / "config.json")["vault_path"], "C:/keep/me.messer")

    def test_list_shows_only_when_needed(self):
        # 一覧を出しっぱなしにするとエディタが狭い（2026-10-26）。探すときだけ出す
        w = self.make_window()
        w.resize(1300, 760)
        w.show()
        self.create(w)
        self.assertTrue(w.list_panel.isVisibleTo(w))  # 開いているメモが無いあいだは出す
        a = self.add(w, "サーバ", "db01")
        self.add(w, "議事録", "東京駅")
        self.assertFalse(w.list_panel.isVisibleTo(w))  # 新しいメモを作ったら隠す
        self.assertFalse(w.side_panel.isVisibleTo(w))
        self.assertFalse(w.list_btn.isChecked())
        app.processEvents()
        self.assertGreater(w.body_stack.width(), w.width() * 0.8)

        w.search_edit.setText("db01")
        w.search_edit.textEdited.emit("db01")  # 打ち込んだら出す
        self.assertTrue(w.list_panel.isVisibleTo(w))
        self.assertTrue(w.list_btn.isChecked())
        w.search_edit.returnPressed.emit()  # Enter で先頭を開いて隠す
        self.assertIs(w.current, a)
        self.assertFalse(w.list_panel.isVisibleTo(w))

        w.list_btn.click()
        self.assertTrue(w.list_panel.isVisibleTo(w))
        w.list_btn.click()
        self.assertFalse(w.list_panel.isVisibleTo(w))

        w.tabs.setCurrentIndex(2)  # カテゴリなら 2 段目のタブから開けるので、出さない（2026-12-29）
        self.assertFalse(w.list_panel.isVisibleTo(w))
        w.tabs.setCurrentIndex(0)  # 「すべて」は 2 段目が無いので出す
        self.assertTrue(w.list_panel.isVisibleTo(w))

        # ロックを解いて入り直したときも、最後に更新したメモを開いて一覧は隠す
        w.lock()
        w.gate.password.setText("pass1234")
        w.gate.submit_btn.click()
        self.assertEqual(w.current.title, "議事録")
        self.assertFalse(w.list_panel.isVisibleTo(w))

    def test_start_opens_last_note_without_list(self):
        # cmd から起動すると一覧が出ていた（2026-10-26）。開いた直後もエディタを広く使う
        w = self.make_window()
        self.create(w)
        self.add(w, "古い", "a")
        self.add(w, "新しい", "b")
        w.save_now()
        w.close()
        self.cfg.forget_key(self.vpath)
        w2 = MainWindow(self.cfg, self.vpath)
        self.addCleanup(w2.close)
        w2.show()
        w2.gate.password.setText("pass1234")
        w2.gate.submit_btn.click()
        self.assertEqual(w2.current.title, "新しい")
        self.assertFalse(w2.list_panel.isVisibleTo(w2))
        self.assertFalse(w2.side_panel.isVisibleTo(w2))

    @unittest.skipUnless(__import__("messertext.dpapi").dpapi.available(), "Windows のみ")
    def test_tabs_visible_when_opened_by_remembered_key(self):
        # 記憶した鍵で開くと窓を出す前にタブを作るので、タブ欄が高さ 0 で見えなかった（2026-10-26）
        w = self.make_window()
        self.create(w)
        self.add(w, "a", "x")
        w.save_now()
        self.cfg.remember_key(self.vpath, w.vault.key)
        w.close()
        w2 = MainWindow(self.cfg, self.vpath)
        self.addCleanup(w2.close)
        self.assertIsNotNone(w2.vault)  # パスワード無しで開いた
        w2.resize(1300, 760)
        w2.show()
        for _ in range(10):
            app.processEvents()
        self.assertGreater(w2.tabs.height(), 10)

    def test_new_note_is_listed_despite_filters(self):
        # 「シークレットだけ」などが掛かっていると、保存済みなのに一覧に出なかった（2026-10-26）
        w = self.make_window()
        self.create(w)
        self.add(w, "既存", "x")
        for setup in (lambda: w.secret_only.setChecked(True),
                      lambda: w.pinned_only.setChecked(True),
                      lambda: (w.date_to.setDate(w.date_to.date().addMonths(-2)), w.range_box.setChecked(True))):
            w.list_btn.click()
            setup()
            note = self.add(w, "新規", "y")
            w.list_btn.click()
            self.assertNotEqual(w.model.row_of(note.id), -1)
            self.assertFalse(w.hidden_banner.isVisibleTo(w))

    def test_banner_when_open_note_is_filtered_out(self):
        w = self.make_window()
        self.create(w)
        a = self.add(w, "a", "x")
        w.list_btn.click()
        w.secret_only.setChecked(True)  # 開いている a は当てはまらない
        self.assertEqual(w.model.row_of(a.id), -1)
        self.assertIs(w.current, a)
        self.assertTrue(w.hidden_banner.isVisibleTo(w))
        w.hidden_clear_btn.click()
        self.assertNotEqual(w.model.row_of(a.id), -1)
        self.assertFalse(w.hidden_banner.isVisibleTo(w))

    @unittest.skipUnless(__import__("messertext.dpapi").dpapi.available(), "Windows のみ")
    def test_resume_without_password_when_remembered(self):
        # 「起動時にパスワードを聞かない」でも、自動ロックからの再開で聞かれた（2026-10-26）
        w = self.make_window()
        self.create(w)
        self.add(w, "a", "x")
        w.save_now()
        w.remember_act.setChecked(True)
        w.toggle_remember(True)
        w._last_activity -= 3600  # 自動ロック
        w._check_idle()
        self.assertIsNone(w.vault)
        self.assertFalse(w.gate.password.isVisibleTo(w.gate))
        w.gate.submit_btn.click()  # パスワード無しで開く
        self.assertIsNotNone(w.vault)
        self.assertEqual(w.current.title, "a")

        # 記憶をやめたら、再開にはパスワードが要る
        w.toggle_remember(False)
        w.lock()
        self.assertTrue(w.gate.password.isVisibleTo(w.gate))
        w.gate.submit_btn.click()
        self.assertIsNone(w.vault)

    def test_secret_body_not_leaked_by_duplicate_or_banner(self):
        w = self.make_window()
        self.create(w)
        s = self.add(w, "", "hunter2\nmore")
        w.secret_box.setChecked(True)
        w.duplicate_note()
        self.assertNotIn("hunter2", w.current.title)
        w.list_btn.click()
        w.pinned_only.setChecked(True)  # 開いている複製は絞り込みで外れ、お知らせが出る
        self.assertTrue(w.hidden_banner.isVisibleTo(w))
        self.assertNotIn("hunter2", w.hidden_label.text())
        for r in range(w.model.rowCount()):
            for c in range(w.model.columnCount()):
                self.assertNotIn("hunter2", str(w.model.data(w.model.index(r, c))))
        self.assertTrue(s.secret)

    def test_second_window_cannot_open_same_vault(self):
        # 同じ保管庫を 2 つで書くと、後から保存した方が前の変更を消した（2026-11-02）
        w = self.make_window()
        self.create(w)
        w2 = MainWindow(self.cfg, self.vpath)
        self.addCleanup(w2.close)
        self.assertIsNone(w2.vault)
        self.assertIn("別の MesserText", w2.gate.error.text())
        w2.gate.password.setText("pass1234")
        w2.gate.submit_btn.click()
        self.assertIsNone(w2.vault)  # パスワードが合っていても開かない
        w.close()
        w2.gate.submit_btn.click()  # 閉じたら開ける
        self.assertIsNotNone(w2.vault)

    def test_external_change_reaches_open_editor(self):
        w = self.make_window()
        self.create(w)
        a = self.add(w, "a", "first")
        w.save_now()
        time.sleep(0.01)
        other = Vault.open(self.vpath, "pass1234")  # 別の PC（OneDrive）の代わり
        other.get(a.id).body = "from elsewhere"
        other.touch(other.get(a.id))
        other.save()
        w._check_disk()
        self.assertIs(w.current, a)
        self.assertEqual(w.editor.toPlainText(), "from elsewhere")

    def test_history_dialog_masks_secret_and_restores(self):
        from messertext.ui.history import HistoryDialog

        w = self.make_window()
        self.create(w)
        n = self.add(w, "t", "old body")
        w.save_now()
        w.editor.setPlainText("new body")
        w.save_now()
        self.assertEqual([h["body"] for h in n.history], ["old body"])
        n.secret = True
        dlg = HistoryDialog(n, 16, revealed=False)
        self.assertEqual(dlg.body_stack.currentIndex(), 1)  # 伏せている
        self.assertNotIn("old body", dlg.view.toPlainText())
        dlg._reveal()
        self.assertEqual(dlg.view.toPlainText(), "old body")
        dlg._restore()
        self.assertEqual(dlg.chosen["body"], "old body")
        w.vault.restore_version(n, dlg.chosen)
        self.assertEqual(n.body, "old body")

    def _second_launch(self, name: str) -> bool:
        """2 つ目の起動の代わり。別のプロセスで _activate_running を呼び、こちらはイベントを回して応える。"""
        import subprocess
        import sys

        src = str(Path(__file__).resolve().parents[1] / "src")
        code = ("import sys; sys.path.insert(0, sys.argv[2]); from PySide6.QtCore import QCoreApplication; "
                "a = QCoreApplication([]); from messertext.app import _activate_running; "
                "print(_activate_running(sys.argv[1]))")
        proc = subprocess.Popen([sys.executable, "-c", code, name, src], stdout=subprocess.PIPE, text=True)
        while proc.poll() is None:
            app.processEvents()
            time.sleep(0.01)
        return proc.stdout.read().strip() == "True"

    def test_second_launch_brings_first_to_front(self):
        from messertext import app as app_mod

        name = app_mod.server_name(self.vpath) + "-test"
        self.assertFalse(self._second_launch(name))  # 誰もいなければ、ふつうに起動する
        w = self.make_window()
        called = []
        w.bring_to_front = lambda: called.append(1)
        server = app_mod._listen(name, w)
        self.addCleanup(server.close)
        self.assertTrue(self._second_launch(name))
        for _ in range(50):
            app.processEvents()
            if called:
                break
            time.sleep(0.02)
        self.assertTrue(called)

    def test_second_launch_ignores_a_pipe_that_lies_about_its_pid(self):
        # 予想できる名前を先に名乗られても、持ち主を確かめて、偽物なら従わずに起動する（2026-11-02 の指摘）
        from PySide6.QtNetwork import QLocalServer

        from messertext import app as app_mod

        name = app_mod.server_name(self.vpath) + "-squat"
        fake = QLocalServer()
        self.addCleanup(fake.close)

        def on_connect():
            conn = fake.nextPendingConnection()
            conn.write(b"4\n")  # 自分ではない PID を名乗る
            conn.flush()

        fake.newConnection.connect(on_connect)
        self.assertTrue(fake.listen(name))
        self.assertFalse(self._second_launch(name))

    def _open(self, w, note):
        w.table.selectRow(w.model.row_of(note.id))
        if w.current is not note:
            w._load_note(note)

    def test_undo_survives_switching_notes(self):
        # 別のメモを開くと、元に戻すの履歴が消えていた（2026-11-02）
        w = self.make_window()
        self.create(w)
        a = self.add(w, "a", "")
        b = self.add(w, "b", "")
        w.list_btn.click()
        self._open(w, a)
        w.editor.insertPlainText("typed in a")
        self._open(w, b)
        self._open(w, a)
        self.assertEqual(w.editor.toPlainText(), "typed in a")
        self.assertTrue(w.editor.document().isUndoAvailable())
        w.editor.undo()
        self.assertEqual(a.body, "")  # 戻した結果もメモに入る

    def test_cursor_position_is_remembered(self):
        from PySide6.QtGui import QTextCursor

        w = self.make_window()
        self.create(w)
        a = self.add(w, "a", "line1\nline2\nline3")
        b = self.add(w, "b", "x")
        w.list_btn.click()
        self._open(w, a)
        c = w.editor.textCursor()
        c.setPosition(8)
        w.editor.setTextCursor(c)
        self._open(w, b)
        self._open(w, a)
        self.assertEqual(w.editor.textCursor().position(), 8)
        # 閉じて開き直しても覚えている（設定に位置の数字だけを書く）
        w.save_now()
        w.close()
        self.assertNotIn("line1", (self.dir / "config.json").read_text(encoding="utf-8"))
        w2 = MainWindow(self.cfg, self.vpath)
        self.addCleanup(w2.close)
        w2.gate.password.setText("pass1234")
        w2.gate.submit_btn.click()
        w2.list_btn.click()
        w2._load_note(w2.vault.get(a.id))
        self.assertEqual(w2.editor.textCursor().position(), 8)

    def test_external_change_is_undoable(self):
        w = self.make_window()
        self.create(w)
        a = self.add(w, "a", "mine")
        w.save_now()
        time.sleep(0.01)
        other = Vault.open(self.vpath, "pass1234")
        other.get(a.id).body = "theirs"
        other.touch(other.get(a.id))
        other.save()
        w._check_disk()
        self.assertEqual(w.editor.toPlainText(), "theirs")
        w.editor.undo()
        self.assertEqual(w.editor.toPlainText(), "mine")

    def test_lock_drops_documents(self):
        w = self.make_window()
        self.create(w)
        self.add(w, "a", "secret text")
        self.assertTrue(w._docs)
        w.lock()
        self.assertEqual(len(w._docs), 0)
        self.assertEqual(w.editor.toPlainText(), "")

    def test_whitespace_marks_paint(self):
        w = self.make_window()
        w.resize(900, 500)
        w.show()
        self.create(w)
        self.add(w, "a", "全角　空白\n\tタブ\n行末  ")
        app.processEvents()
        w.editor.grab()  # 描いても落ちない
        w.toggle_whitespace(False)
        self.assertFalse(w.editor.show_whitespace)

    def test_vertical_note_view_and_edit(self):
        w = self.make_window()
        w.resize(900, 500)
        w.show()
        self.create(w)
        a = self.add(w, "縦", "吾輩は猫である。\n名前はまだ無い。")
        b = self.add(w, "横", "ふつうのメモ")
        w._load_note(a)
        self.assertFalse(w.mode_btn.isVisible())
        w.vertical_box.setChecked(True)
        app.processEvents()
        self.assertTrue(a.vertical)
        self.assertIs(w.body_stack.currentWidget(), w.vview)
        self.assertEqual(w.vview.text(), a.body)
        self.assertTrue(w.mode_btn.isVisible())
        self.assertEqual(w.vview.column_count(), 2)  # 1 行（段落）ごとに列を始める
        w.vview.grab()  # 描いても落ちない

        # 押した字の位置から横書きのエディタで直す。戻すと縦書きの表示に新しい中身が出る
        猫 = next(c for c in w.vview.cells() if c.text == "猫")
        r = w.vview.cell_rect(猫)
        self.assertEqual(w.vview.index_at(r.center() - QPointF(0, 2)), 猫.i)  # マスの上半分は字の前
        self.assertEqual(w.vview.index_at(r.center() + QPointF(0, 2)), 猫.j)  # 下半分は字の後ろ
        QTest.mouseDClick(w.vview.viewport(), Qt.MouseButton.LeftButton, pos=(r.center() - QPointF(0, 2)).toPoint())
        self.assertIs(w.body_stack.currentWidget(), w.editor)
        self.assertEqual(w.editor.textCursor().position(), 3)
        w.editor.insertPlainText("黒")
        w.toggle_vertical_edit()
        self.assertIs(w.body_stack.currentWidget(), w.vview)
        self.assertEqual(w.vview.text(), "吾輩は黒猫である。\n名前はまだ無い。")

        # 検索・元に戻すはエディタへ移ってから
        w._open_find(False)
        self.assertIs(w.body_stack.currentWidget(), w.editor)
        w.findbar.close_bar()
        w.toggle_vertical_edit()
        undo = next(x for x in w.actions() if x.text() == "元に戻す")
        undo.trigger()
        self.assertIs(w.body_stack.currentWidget(), w.editor)
        self.assertEqual(a.body, "吾輩は猫である。\n名前はまだ無い。")

        # ほかのメモは横書きのまま。戻ってくると縦書きの表示から始まる
        w._load_note(b)
        self.assertIs(w.body_stack.currentWidget(), w.editor)
        w._load_note(a)
        self.assertIs(w.body_stack.currentWidget(), w.vview)

        # 印は保管庫に残る
        w.save_now()
        self.assertTrue(Vault.open(self.vpath, "pass1234").get(a.id).vertical)

    def test_vertical_view_hides_secret_and_clears_on_lock(self):
        w = self.make_window()
        self.create(w)
        a = self.add(w, "", "hunter2")
        w.secret_box.setChecked(True)
        w.vertical_box.setChecked(True)
        self.assertEqual(w.vview.text(), "hunter2")  # 自分で付けた直後は伏せない
        self.add(w, "x", "y")
        w._load_note(a)
        self.assertIs(w.body_stack.currentWidget(), w.cover)
        self.assertEqual(w.vview.text(), "")  # 伏せているあいだは縦書きの表示にも置かない
        w.reveal()
        self.assertIs(w.body_stack.currentWidget(), w.vview)
        self.assertEqual(w.vview.text(), "hunter2")
        w.lock()
        self.assertEqual(w.vview.text(), "")

    def test_refilter_keeps_undo(self):
        w = self.make_window()
        self.create(w)
        self.add(w, "t", "")
        w.editor.insertPlainText("abc")
        w.pin_box.setChecked(True)  # 一覧を作り直しても本文を読み直さない
        self.assertTrue(w.editor.document().isUndoAvailable())

    def test_combo_popups_use_styled_delegate(self):
        # 編集できない combo の既定（メニュー風の delegate）では、選択中の行が白地に白文字になった（2026-10-26）
        from PySide6.QtWidgets import QComboBox, QStyledItemDelegate

        w = self.make_window()
        combos = w.findChildren(QComboBox)
        self.assertIn(w.cat_combo, combos)
        for c in combos:
            with self.subTest(c.objectName() or repr(c)):
                self.assertIs(type(c.itemDelegate()), QStyledItemDelegate)

    def test_ruler_matches_text_width(self):
        # 目盛りの 1 桁＝半角 1 文字、全角は 2 桁。奇数ピクセルだと全角が 2 倍にならずずれた（2026-10-26）
        from PySide6.QtGui import QTextCursor

        w = self.make_window()
        w.resize(1300, 760)
        w.show()
        self.create(w)
        self.add(w, "t", "abcdefghij\nあいうえお\n\tx")
        ed = w.editor
        # QSS の QWidget の font-family が効いて Yu Gothic UI（等幅でない）になっていた
        from PySide6.QtGui import QFontInfo

        self.assertIn(QFontInfo(ed.font()).family(), ("BIZ UDGothic", "MS Gothic"))
        self.assertTrue(ed._ruler.isVisible())
        for px in (11, 12, 15, 16, 22, 30):
            ed.set_font_px(px)
            self.assertEqual(ed.font_px() % 2, 0)
            app.processEvents()
            for line, cols in ((0, 10), (1, 10), (2, 5)):  # タブは 4 桁、その後の x で 5
                c = QTextCursor(ed.document().findBlockByNumber(line))
                c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                ed.setTextCursor(c)
                with self.subTest(px=px, line=line):
                    self.assertEqual(ed.cursor_display_column(), cols)
                    self.assertAlmostEqual(ed.cursorRect().left(), ed.column_x(cols), delta=1)
        ed.set_font_px(16)
        w.toggle_ruler(False)
        self.assertFalse(ed._ruler.isVisible())

    def click_note_tab(self, w, i):
        QTest.mouseClick(w.note_tabs, Qt.MouseButton.LeftButton, pos=w.note_tabs.tabRect(i).center())

    def test_note_tabs_open_with_one_click(self):
        # カテゴリを選ぶと一覧が出て、そこからダブルクリックで開くのが面倒だった（2026-12-29）
        w = self.make_window()
        w.resize(1300, 760)
        w.show()
        self.create(w)
        a = self.add(w, "A & B", "aaa", tab=1)
        b = self.add(w, "b", "bbb")
        c = self.add(w, "c", "ccc", tab=2)
        bar = w.note_tabs
        ids = lambda: [bar.tabData(i) for i in range(bar.count())]  # noqa: E731
        self.assertEqual(ids(), [c.id])
        w.tabs.setCurrentIndex(0)
        self.assertFalse(bar.isVisibleTo(w))  # 「すべて」には出さない
        w.tabs.setCurrentIndex(1)
        self.assertTrue(bar.isVisibleTo(w))
        app.processEvents()
        self.assertGreater(bar.height(), 10)
        self.assertEqual(ids(), [b.id, a.id])  # 新しいものが先
        self.assertEqual(bar.tabText(1), "A && B")
        self.assertIs(w.current, c)
        self.assertTrue(bar.property("noneOpen"))  # 開いているメモは別のカテゴリ

        self.click_note_tab(w, 0)  # Qt の上では選択中のタブ（currentChanged が出ない）でも開く
        self.assertIs(w.current, b)
        self.assertFalse(bar.property("noneOpen"))
        self.assertFalse(w.list_panel.isVisibleTo(w))  # 開いたら一覧は隠す
        self.click_note_tab(w, 1)
        self.assertIs(w.current, a)
        self.assertEqual(w.editor.toPlainText(), "aaa")

        # 書き換えても順は動かず、題はすぐ変わる。ピン留めは先頭へ
        w.title_edit.setText("改題")
        w.title_edit.textEdited.emit("改題")
        self.assertEqual((ids(), bar.tabText(1)), ([b.id, a.id], "改題"))
        w.pin_box.setChecked(True)
        self.assertEqual((ids(), bar.currentIndex()), ([a.id, b.id], 0))

        # 絞り込みで消えない
        w.search_edit.setText("bbb")
        w.secret_only.setChecked(True)
        self.assertEqual(len(ids()), 2)
        w.clear_filters()

        w.tabs.setCurrentIndex(3)
        self.assertTrue(w.note_tabs_empty.isVisibleTo(w))
        w.tabs.setCurrentIndex(1)
        self.click_note_tab(w, 1)
        w.trash_current()
        self.assertEqual(ids(), [a.id])
        w.lock()
        self.assertEqual(bar.count(), 0)

    def test_note_tabs_scroll_buttons_show_arrows(self):
        # QToolButton の余白で矢印が消え、白い細い四角になっていた（2026-12-29）
        from PySide6.QtWidgets import QToolButton

        w = self.make_window()
        w.resize(900, 600)
        w.show()
        self.create(w)
        for i in range(20):
            self.add(w, f"長めの題のメモ {i}", "x", tab=1)
        app.processEvents()
        w.note_tabs.setCurrentIndex(10)  # 左右どちらにも送れる
        app.processEvents()
        buttons = [b for b in w.note_tabs.findChildren(QToolButton) if b.isVisible()]
        self.assertEqual(len(buttons), 2)
        for b in buttons:
            img = b.grab().toImage()
            mid = [img.pixelColor(x, y).lightness() for x in range(6, img.width() - 6)
                   for y in range(6, img.height() - 6)]
            self.assertLess(min(mid), 128)  # 矢印の濃い色がある

    def test_note_tabs_do_not_leak_secret_body(self):
        w = self.make_window()
        self.create(w)
        self.add(w, "", "hunter2", tab=1)
        self.assertIn("hunter2", w.note_tabs.tabText(0))
        w.secret_box.setChecked(True)
        self.assertNotIn("hunter2", w.note_tabs.tabText(0) + w.note_tabs.tabToolTip(0))

    def test_links_open_with_ctrl_click(self):
        w = self.make_window()
        w.resize(1300, 760)
        w.show()
        self.create(w)
        note = self.add(w, "t", "😀 見る https://example.com/a。次\n二行目")
        before = note.updated, note.body
        app.processEvents()
        ed = w.editor
        self.assertEqual([k[2] for k in ed.links()], ["https://example.com/a"])
        start = ed.links()[0][0]
        c = ed.textCursor()
        c.setPosition(start + 3)
        on = ed.cursorRect(c).center()
        on.setX(on.x() + 3)
        c.setPosition(0)
        off = ed.cursorRect(c).center()
        ctrl = Qt.KeyboardModifier.ControlModifier
        left = Qt.MouseButton.LeftButton
        with mock.patch("messertext.ui.main_window.QDesktopServices.openUrl", return_value=True) as op:
            QTest.mouseClick(ed.viewport(), left, pos=on)  # ふつうのクリックはカーソルを置くだけ
            QTest.mouseClick(ed.viewport(), left, ctrl, pos=off)
            far = on + type(on)(600, 0)  # 行の右の余白
            QTest.mouseClick(ed.viewport(), left, ctrl, pos=far)
            op.assert_not_called()
            QTest.mouseClick(ed.viewport(), left, ctrl, pos=on)
            op.assert_called_once()
            self.assertEqual(op.call_args[0][0].toString(), "https://example.com/a")

            op.reset_mock()
            w._open_link("file:///C:/Windows/notepad.exe")
            op.assert_not_called()

            self.assertEqual((note.updated, note.body), before)  # 色付けやクリックで書き換え扱いにしない

            # 縦書きの表示でも開ける
            w.vertical_box.setChecked(True)
            app.processEvents()
            v = w.vview
            for upright in (True, False):
                op.reset_mock()
                v.set_upright(upright)
                cell = next(x for x in v.cells() if x.i <= note.body.index("https") + 1 < x.j)
                QTest.mouseClick(v.viewport(), left, ctrl, pos=v.cell_rect(cell).center().toPoint())
                op.assert_called_once()
                self.assertEqual(op.call_args[0][0].toString(), "https://example.com/a")
            self.assertIs(w.body_stack.currentWidget(), v)
            v.grab()

        # 書き換えたら探し直す
        w.vertical_box.setChecked(False)
        ed.selectAll()
        ed.insertPlainText("x")
        self.assertEqual(ed.links(), [])

    def test_copy_is_plain_text_only(self):
        # HTML も渡していて、ChatGPT に貼ると改行が 2 行になった（2026-12-29）
        from messertext.ui.history import HistoryDialog

        w = self.make_window()
        self.create(w)
        note = self.add(w, "t", "一\n二\n\n四 😀")
        w.save_now()
        dlg = HistoryDialog(note, 16, True, w)
        dlg.view.setPlainText(note.body)
        for view in (w.editor, dlg.view):
            view.selectAll()
            data = view.createMimeDataFromSelection()
            self.assertEqual(data.formats(), ["text/plain"])
            self.assertEqual(data.text(), note.body)

    def test_line_ops(self):
        w = self.make_window()
        self.create(w)
        self.add(w, "t", "1\n2\n3")
        w.editor.go_to_line(2)
        w.editor.duplicate_lines()
        self.assertEqual(w.editor.toPlainText(), "1\n2\n2\n3")
        w.editor.delete_lines()
        self.assertEqual(w.editor.toPlainText(), "1\n2\n3")
        w.editor.go_to_line(1)
        w.editor.move_lines(1)
        self.assertEqual(w.editor.toPlainText(), "2\n1\n3")


if __name__ == "__main__":
    unittest.main()
