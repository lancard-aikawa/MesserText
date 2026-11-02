"""保管庫を開く（解除する）・作る画面と、パスワード変更のダイアログ。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

MIN_PASSWORD = 4


class GatePage(QWidget):
    submitted = Signal(str, bool)  # パスワード, この PC で記憶する
    chooseFile = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode = "unlock"
        self.locked = False
        self.recall = False
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("QFrame#card { background: white; border: 1px solid #c3c8d0; border-radius: 8px; }")
        card.setFixedWidth(460)

        self.heading = QLabel()
        self.heading.setStyleSheet("font-size: 15pt; font-weight: bold;")
        self.lead = QLabel()
        self.lead.setWordWrap(True)
        self.lead.setObjectName("hint")
        self.path_label = QLabel()
        self.path_label.setWordWrap(True)
        self.path_label.setObjectName("chip")
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.password = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText="パスワード")
        self.confirm = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText="もう一度")
        self.show_box = QCheckBox("パスワードを表示")
        self.remember = QCheckBox("この PC のこのユーザーでは、起動時にパスワードを聞かない")
        self.remember.setToolTip(
            "Windows の DPAPI で鍵を包んで設定に保存します。\n"
            "この Windows アカウントでログインできる人は、パスワード無しで開けるようになります。\n"
            "ロック（Ctrl+L）や自動ロックは画面を隠すだけになり、［開く］で戻れます。"
        )
        self.error = QLabel()
        self.error.setStyleSheet("color: #b3261e;")
        self.error.setWordWrap(True)
        self.submit_btn = QPushButton()
        self.submit_btn.setObjectName("primary")
        self.submit_btn.setDefault(True)
        self.file_btn = QPushButton("別の保管庫ファイルを選ぶ…")

        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(10)
        for w in (self.heading, self.lead, self.path_label, self.password, self.confirm,
                  self.show_box, self.remember, self.error):
            lay.addWidget(w)
        btns = QHBoxLayout()
        btns.addWidget(self.file_btn)
        btns.addStretch(1)
        btns.addWidget(self.submit_btn)
        lay.addLayout(btns)

        outer = QVBoxLayout(self)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)

        self.show_box.toggled.connect(self._toggle_echo)
        self.submit_btn.clicked.connect(self._submit)
        self.password.returnPressed.connect(self._submit)
        self.confirm.returnPressed.connect(self._submit)
        self.file_btn.clicked.connect(self.chooseFile.emit)

    def _toggle_echo(self, on: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
        self.password.setEchoMode(mode)
        self.confirm.setEchoMode(mode)

    def setup(self, mode: str, path: Path, remember_available: bool, remembered: bool, locked: bool = False):
        self.mode = mode
        self.locked = locked
        # 「起動時にパスワードを聞かない」にしているなら、ロックからの再開でも聞かない（2026-10-26）。
        # 記憶した鍵で開ける人は再起動しても開けるので、ここで聞いても守りは増えない
        self.recall = locked and remembered and remember_available
        for w in (self.password, self.show_box):
            w.setVisible(not self.recall)
        self.path_label.setText(str(path))
        self.password.clear()
        self.confirm.clear()
        self.error.clear()
        self.confirm.setVisible(mode == "create")
        self.remember.setVisible(remember_available and not locked)
        self.remember.setChecked(remembered)
        self.file_btn.setVisible(not locked)
        if mode == "create":
            self.heading.setText("新しい保管庫を作る")
            self.lead.setText("メモはすべてこのパスワードで暗号化して保存します。"
                              "パスワードを忘れると、中身は取り出せません。")
            self.submit_btn.setText("作成して開く")
        elif self.recall:
            self.heading.setText("ロック中")
            self.lead.setText("この PC では記憶した鍵で開きます（Enter でも開きます）。")
            self.submit_btn.setText("開く")
        elif locked:
            self.heading.setText("ロック中")
            self.lead.setText("パスワードを入れると、作業に戻ります。")
            self.submit_btn.setText("ロックを解除")
        else:
            self.heading.setText("MesserText を開く")
            self.lead.setText("保管庫のパスワードを入れてください。")
            self.submit_btn.setText("開く")
        if self.recall:
            self.submit_btn.setFocus()
        else:
            self.password.setFocus()

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.password.selectAll()
        self.password.setFocus()

    def _submit(self) -> None:
        if self.recall:
            self.submitted.emit("", False)
            return
        pw = self.password.text()
        if self.mode == "create":
            if len(pw) < MIN_PASSWORD:
                self.show_error(f"パスワードは {MIN_PASSWORD} 文字以上にしてください")
                return
            if pw != self.confirm.text():
                self.show_error("2 つのパスワードが一致しません")
                return
        elif not pw:
            self.show_error("パスワードを入れてください")
            return
        self.error.setText("確かめています…")
        self.repaint()
        self.submitted.emit(pw, self.remember.isVisible() and self.remember.isChecked())


class ChangePasswordDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("パスワードの変更")
        self.current = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.new = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.confirm = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.error = QLabel()
        self.error.setStyleSheet("color: #b3261e;")
        form = QFormLayout()
        form.addRow("いまのパスワード", self.current)
        form.addRow("新しいパスワード", self.new)
        form.addRow("もう一度", self.confirm)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("変更する")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("やめる")
        buttons.accepted.connect(self._check)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.error)
        lay.addWidget(buttons)

    def _check(self) -> None:
        if len(self.new.text()) < MIN_PASSWORD:
            self.error.setText(f"新しいパスワードは {MIN_PASSWORD} 文字以上にしてください")
        elif self.new.text() != self.confirm.text():
            self.error.setText("新しいパスワードが一致しません")
        else:
            self.accept()
