"""見た目。押せるものは枠と塗り・hover・押下・フォーカスの変化・指のカーソルを付ける。

主役のボタン（objectName が primary）は塗り、脇役は薄い塗り＋枠。素の文字だけのボタンは作らない。
押せない札（件数・状態）は QLabel#chip で平らに出し、角を丸めない四角で押せるものと形を分ける。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QComboBox,
    QStyledItemDelegate,
    QTabBar,
    QWidget,
)

ACCENT = "#2f6fd6"
ACCENT_DARK = "#2559b0"

STYLESHEET = f"""
QWidget {{ font-family: "Yu Gothic UI", "Meiryo UI", sans-serif; }}
QMainWindow, QDialog {{ background: #f6f7f9; }}

QPushButton, QToolButton {{
    border: 1px solid #8a8f98; border-radius: 5px; padding: 4px 12px;
    background: #ffffff; color: #1d2330;
}}
QPushButton:hover, QToolButton:hover {{ background: #e6eefb; border-color: {ACCENT}; }}
QPushButton:pressed, QToolButton:pressed {{ background: #c9d9f5; }}
QPushButton:focus, QToolButton:focus {{ border: 2px solid {ACCENT}; }}
QPushButton:disabled, QToolButton:disabled {{ color: #a0a4ab; border-color: #c8ccd2; background: #f0f1f3; }}
QPushButton:checked, QToolButton:checked {{ background: #d4e2fa; border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; color: white; border-color: {ACCENT_DARK}; font-weight: bold; }}
QPushButton#primary:hover {{ background: {ACCENT_DARK}; }}
QPushButton#primary:pressed {{ background: #1c4790; }}
QPushButton#danger {{ color: #b3261e; border-color: #c9837e; }}
QPushButton#danger:hover {{ background: #fbe9e7; border-color: #b3261e; }}

QTabBar::tab {{
    background: #e4e6ea; color: #5f6672; padding: 6px 16px; margin-right: 2px;
    border: 1px solid #c3c8d0; border-bottom: none;
    border-top-left-radius: 5px; border-top-right-radius: 5px;
}}
QTabBar::tab:hover:!selected {{ background: #eef3fc; color: #1d2330; }}
QTabBar::tab:selected {{
    background: #ffffff; color: #000000; font-weight: bold;
    border-top: 3px solid {ACCENT};
}}

/* 入りきらないタブを送るボタン。上の QToolButton の余白のままだと矢印が消える */
QTabBar::scroller {{ width: 52px; }}
QTabBar QToolButton {{ padding: 0; }}
/* 2 段目: 選んだカテゴリのメモ。1 段目より小さく、下に線を引いて段の違いを見せる */
QTabBar#notetabs::tab {{
    background: #f3f5f8; padding: 3px 10px; margin-right: 3px; margin-bottom: 2px;
    border: 1px solid #b6bcc6; border-radius: 4px;
}}
QTabBar#notetabs::tab:hover {{ background: #e6eefb; color: #1d2330; border-color: {ACCENT}; }}
QTabBar#notetabs::tab:selected {{
    background: #d4e2fa; color: #000000; font-weight: normal; border: 1px solid {ACCENT};
}}
/* QTabBar は「どれも選んでいない」にできない。開いているメモがこの段に無いときは、選択の見た目を消す */
QTabBar#notetabs[noneOpen="true"]::tab:selected {{
    background: #f3f5f8; color: #5f6672; border-color: #b6bcc6;
}}
QTabBar#notetabs[noneOpen="true"]::tab:selected:hover {{ background: #e6eefb; color: #1d2330; border-color: {ACCENT}; }}

QLineEdit, QPlainTextEdit, QComboBox, QDateEdit {{
    border: 1px solid #b6bcc6; border-radius: 4px; background: #ffffff; padding: 3px 5px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDateEdit:focus {{ border: 2px solid {ACCENT}; }}
QComboBox:hover, QDateEdit:hover {{ border-color: {ACCENT}; }}
QLineEdit#search {{ font-size: 11pt; padding: 5px 8px; }}
/* 上の QWidget の font-family がエディタにも効き、setFont した等幅フォントを上書きしていた
   （Yu Gothic UI で描かれ、目盛りと合わなかった。2026-10-26）。エディタだけ等幅に戻す */
QPlainTextEdit#body {{ font-family: "BIZ UDGothic", "MS Gothic"; }}

QTableView, QListWidget {{
    background: #ffffff; border: 1px solid #c3c8d0; alternate-background-color: #f8f9fb;
    selection-background-color: #cfe0fb; selection-color: #000000;
}}
QTableView::item:hover, QListWidget::item:hover {{ background: #eaf1fc; }}
QTableView::item:selected, QListWidget::item:selected {{ background: #cfe0fb; color: #000000; }}
QHeaderView::section {{ background: #eceef2; border: none; border-right: 1px solid #d3d7de; padding: 4px; }}

/* QComboBox に背景を付けると、編集できない combo の一覧は選択中の行が白地に白文字になる
   （2026-10-26 確認）。一覧・メニュー・カレンダーの選択色は必ずここで明示する */
QComboBox QAbstractItemView, QCalendarWidget QAbstractItemView {{
    background: #ffffff; color: #1d2330; outline: 0;
    selection-background-color: #cfe0fb; selection-color: #000000;
}}
QComboBox QAbstractItemView::item {{ min-height: 22px; padding: 2px 6px; }}
QComboBox QAbstractItemView::item:selected, QComboBox QAbstractItemView::item:hover {{
    background: #cfe0fb; color: #000000;
}}
QMenuBar::item:selected, QMenu::item:selected {{ background: #cfe0fb; color: #000000; }}
QMenu::item:disabled {{ color: #a0a4ab; }}

QCheckBox:hover {{ color: {ACCENT_DARK}; }}
QGroupBox {{ font-weight: bold; border: 1px solid #d3d7de; border-radius: 6px; margin-top: 10px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; }}

QLabel#chip {{ background: #e9ebef; color: #3d4450; padding: 2px 8px; border-radius: 0px; }}
QLabel#hint {{ color: #6b7280; }}
QFrame#findbar {{ background: #eef1f6; border: 1px solid #c3c8d0; border-radius: 5px; }}
QFrame#notice {{ background: #fff4d6; border: 1px solid #e0b84a; border-radius: 0px; }}
QFrame#cover {{ background: #fdf6e3; border: 1px dashed #c8a24a; border-radius: 6px; }}
"""


def apply_pointer_cursors(root: QWidget) -> None:
    """押せる部品すべてに指のカーソルを付ける（QSS では cursor を指定できない）。"""
    for w in root.findChildren(QWidget):
        if isinstance(w, QComboBox) and not isinstance(w.itemDelegate(), QStyledItemDelegate):
            # 編集できない combo の既定の描き方（メニュー風）は QSS の ::item を無視し、
            # 選択中の行が白地に白文字や枠だけになる。普通の描き方に替えて QSS の色を効かせる
            w.setItemDelegate(QStyledItemDelegate(w))
        if isinstance(w, (QAbstractButton, QTabBar, QComboBox)):
            w.setCursor(Qt.CursorShape.PointingHandCursor)
        elif isinstance(w, QAbstractItemView):
            w.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
