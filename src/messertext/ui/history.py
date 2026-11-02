"""メモの履歴（前の版）を見て、選んだ版に戻すダイアログ。"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from ..store import SECRET_TITLE, Note
from .editor import monospace_font
from .style import apply_pointer_cursors


def _when(at: str) -> str:
    try:
        return datetime.fromisoformat(at).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return at or "日時不明"


class HistoryDialog(QDialog):
    """選んだ版は self.chosen に入る（戻すを押したときだけ）。"""

    def __init__(self, note: Note, font_px: int, revealed: bool, parent=None):
        super().__init__(parent)
        self.note = note
        self.chosen: dict | None = None
        self._revealed = revealed or not note.secret
        self.setWindowTitle(f"履歴 — {note.display_title}")
        self.resize(900, 560)

        self.list = QListWidget()
        # 新しい順。いまの中身を先頭に置き、比べられるようにする
        now = QListWidgetItem(f"いま　{_when(note.updated)}　{len(note.body)} 文字")
        now.setData(Qt.ItemDataRole.UserRole, None)
        self.list.addItem(now)
        for h in reversed(note.history):
            it = QListWidgetItem(f"{_when(h.get('at'))}　{len(h.get('body', ''))} 文字")
            it.setData(Qt.ItemDataRole.UserRole, h)
            self.list.addItem(it)

        self.view = QPlainTextEdit(readOnly=True)
        self.view.setObjectName("body")
        self.view.setFont(monospace_font(font_px))
        self.view_title = QLabel()
        self.view_title.setStyleSheet("font-weight: bold;")
        cover = QWidget()
        cl = QVBoxLayout(cover)
        cl.addStretch(1)
        msg = QLabel("シークレットのメモです。中身は伏せてあります。")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        reveal_btn = QPushButton("表示")
        reveal_btn.setObjectName("primary")
        reveal_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogContentsView))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(reveal_btn)
        row.addStretch(1)
        cl.addWidget(msg)
        cl.addLayout(row)
        cl.addStretch(2)
        self.body_stack = QStackedWidget()
        self.body_stack.addWidget(self.view)
        self.body_stack.addWidget(cover)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.view_title)
        rl.addWidget(self.body_stack, 1)

        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(right)
        split.setSizes([260, 640])

        hint = QLabel("版を選ぶと右に中身が出ます。戻すと、いまの中身も履歴に残ります（戻したことも取り消せます）。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.restore_btn = QPushButton("戻す")
        self.restore_btn.setObjectName("primary")
        self.restore_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload))
        self.restore_btn.setToolTip("選んだ版の題と本文に戻す")
        close_btn = QPushButton("閉じる")
        close_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogCloseButton))
        bar = QHBoxLayout()
        bar.addWidget(hint, 1)
        bar.addWidget(close_btn)
        bar.addWidget(self.restore_btn)

        lay = QVBoxLayout(self)
        lay.addWidget(split, 1)
        lay.addLayout(bar)

        self.list.currentRowChanged.connect(self._show)
        reveal_btn.clicked.connect(self._reveal)
        close_btn.clicked.connect(self.reject)
        self.restore_btn.clicked.connect(self._restore)
        self.list.setCurrentRow(1 if self.list.count() > 1 else 0)
        apply_pointer_cursors(self)

    def _selected(self) -> dict | None:
        it = self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _show(self, _row: int) -> None:
        v = self._selected()
        title = (v or {}).get("title") if v is not None else self.note.title
        body = (v or {}).get("body", "") if v is not None else self.note.body
        if self._revealed:
            self.view_title.setText(title or "(無題)")
            self.view.setPlainText(body)
            self.body_stack.setCurrentIndex(0)
        else:
            self.view_title.setText(title or SECRET_TITLE)
            self.view.clear()
            self.body_stack.setCurrentIndex(1)
        self.restore_btn.setEnabled(v is not None)

    def _reveal(self) -> None:
        self._revealed = True
        self._show(self.list.currentRow())

    def _restore(self) -> None:
        v = self._selected()
        if v is not None:
            self.chosen = v
            self.accept()
