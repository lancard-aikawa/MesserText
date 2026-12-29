"""メインの窓。上にカテゴリのタブ、左に絞り込み、中央に一覧、右にエディタ。"""

from __future__ import annotations

import hmac
import json
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QDate,
    QEvent,
    QModelIndex,
    QObject,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import QAction, QBrush, QColor, QDesktopServices, QFont, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDateEdit,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTabBar,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import crypto, dpapi, search, textops, version
from ..config import Config
from ..instance import VaultBusy, VaultLock, lock_path
from ..store import UNCATEGORIZED, Note, Vault, VaultReplaced, today_iso
from .editor import DEFAULT_PX, FindBar, TextEditor, monospace_font
from .gate import ChangePasswordDialog, GatePage
from .history import HistoryDialog
from .style import apply_pointer_cursors
from .vertical import VerticalView

TAB_ALL = "\0all"
TAB_TRASH = "\0trash"
SAVE_DELAY_MS = 800
NOTE_TAB_PX = 170  # メモのタブに出す題の幅
DISK_CHECK_MS = 3000
DOC_CACHE_LIMIT = 30  # 元に戻すの履歴を持っておくメモの数（最近開いた順）
CURSOR_MEMORY_LIMIT = 500  # カーソル位置を覚えておくメモの数
BUSY_MESSAGE = ("この保管庫は別の MesserText で開いています。そちらを閉じてから、もう一度押してください"
                "（同じ保管庫を 2 つで書くと、後から保存した方が前の変更を消します）")

SEARCH_HELP = """<b>検索の書き方</b><br>
<code>りんご みかん</code> … 両方を含む（全角スペースでも可）<br>
<code>りんご OR みかん</code> … どちらかを含む<br>
<code>-みかん</code> … 含まない<br>
<code>"東京 駅"</code> … ひとかたまりの語句<br>
大文字・小文字、全角・半角の英数字は区別しません。<br><br>
<b>絞り込み</b><br>
タブ（カテゴリ）・案件・年月・期間・検索語は、すべて同時にかかります（AND）。<br>
案件と年月は、チェックを付けたものの<b>どれか</b>に当てはまるメモを出します。
何も付けなければ絞りません。"""

KEYS_HELP = """<b>エディタのキー</b><br>
Ctrl+F 検索 ／ Ctrl+H 置換 ／ F3・Shift+F3 次・前を検索 ／ Ctrl+G 行へ移動<br>
Ctrl+D 行（選択）の複製 ／ Ctrl+Shift+K 行の削除 ／ Alt+↑↓ 行の移動<br>
Tab・Shift+Tab 選択した行の字下げ ／ F5 日時の挿入<br>
Ctrl+クリック リンク（URL）を開く。右クリックでコピーもできる<br>
Ctrl+ホイール・Ctrl+＋／－ 文字の大きさ ／ Ctrl+0 元の大きさ<br>
縦書きのメモ: Ctrl+T 縦書きの表示と編集の切り替え ／ ダブルクリック・Enter その位置から編集 ／
ホイール・←→・PgUp・PgDn 送る ／ Home 書き出しへ<br><br>
<b>全体</b><br>
Ctrl+N 新しいメモ ／ Ctrl+S 保存 ／ Ctrl+L ロック ／ Ctrl+R シークレットの中身を表示<br>
Ctrl+PgUp・PgDn タブの切り替え<br><br>
<b>一覧</b><br>
カテゴリのタブを選ぶと、下の段にそのカテゴリのメモが並ぶ。クリックで開く<br>
Ctrl+E 一覧を出して検索欄へ ／ Esc 一覧を隠してエディタへ<br>
一覧の行: クリックで右に表示、ダブルクリック・Enter で開いて一覧を閉じる<br>
検索欄で Enter … 先頭のメモを開いて一覧を閉じる"""


class NotesModel(QAbstractTableModel):
    COLUMNS = ["", "日付", "カテゴリ", "案件", "タイトル", "内容・一致箇所"]

    def __init__(self):
        super().__init__()
        self.hits: list[search.Hit] = []

    def set_hits(self, hits: list[search.Hit]) -> None:
        self.beginResetModel()
        self.hits = hits
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.hits)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLUMNS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        hit = self.hits[index.row()]
        n = hit.note
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return ("★" if n.pinned else "") + ("鍵" if n.secret else "")
            if col == 1:
                return n.date
            if col == 2:
                return n.category or UNCATEGORIZED
            if col == 3:
                return n.project
            if col == 4:
                return n.display_title  # シークレットで題が空なら store が伏せる
            if col == 5:
                return (f"[{hit.match_count}件] " if hit.match_count else "") + hit.snippet
        if role == Qt.ItemDataRole.ToolTipRole and col == 4:
            return f"作成 {n.created}\n更新 {n.updated}"
        if role == Qt.ItemDataRole.ForegroundRole:
            if col == 0:
                return QBrush(QColor("#c77700"))
            if col == 5:
                return QBrush(QColor("#5f6672"))
        if role == Qt.ItemDataRole.FontRole and col == 4:
            f = QFont()
            f.setBold(n.pinned)
            return f
        return None

    def row_of(self, note_id: str) -> int:
        for i, h in enumerate(self.hits):
            if h.note.id == note_id:
                return i
        return -1

    def refresh_note(self, note_id: str) -> None:
        r = self.row_of(note_id)
        if r >= 0:
            self.dataChanged.emit(self.index(r, 0), self.index(r, len(self.COLUMNS) - 1))


class _ActivityFilter(QObject):
    def __init__(self, on_activity):
        super().__init__()
        self.on_activity = on_activity

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.Wheel):
            self.on_activity()
        return False


class MainWindow(QMainWindow):
    def __init__(self, config: Config, vault_path: Path, remember_path: bool = True):
        super().__init__()
        self.config = config
        self.vault_path = vault_path
        # --vault で渡した保管庫は、その起動だけで使う（次の起動で開く保管庫は変えない）
        self.remember_path = remember_path
        self.vault: Vault | None = None
        self.current: Note | None = None
        self._loading = False
        self._keep_current = False
        self._revealed = False
        self._editing = False  # 縦書きのメモを、いま横書きのエディタで直しているか
        self._last_activity = time.monotonic()

        self.setWindowTitle(f"MesserText {version.__version__}")
        self.resize(1400, 860)

        self.stack = QStackedWidget()
        self.gate = GatePage()
        self.work = self._build_work()
        self.stack.addWidget(self.gate)
        self.stack.addWidget(self.work)
        self.setCentralWidget(self.stack)
        self._build_menus()
        self.status = self.statusBar()
        self.pos_label = QLabel()
        self.save_label = QLabel()
        self.save_label.setObjectName("chip")
        self.status.addPermanentWidget(self.pos_label)
        self.status.addPermanentWidget(self.save_label)
        # 版と、いま動いているのがソースか exe か・いつのコードか（反映されたかの切り分け用）
        self.version_label = QLabel(version.short_label())
        self.version_label.setObjectName("chip")
        self.version_label.setToolTip(version.long_text())
        self.status.addPermanentWidget(self.version_label)

        self.save_timer = QTimer(self, singleShot=True, interval=SAVE_DELAY_MS, timeout=self.save_now)
        self.lock_timer = QTimer(self, interval=20_000, timeout=self._check_idle)
        self.lock_timer.start()
        # 外（OneDrive の別の PC など）での書き換えを見に行く
        self.disk_timer = QTimer(self, interval=DISK_CHECK_MS, timeout=self._check_disk)
        self.disk_timer.start()
        self.vault_lock: VaultLock | None = None
        self._docs: OrderedDict = OrderedDict()  # メモの id → 文書（最近開いたもの）
        self._blank_doc = self.editor.make_document("")  # メモを開いていないとき
        self._cursors: OrderedDict = OrderedDict()  # メモの id → カーソルとスクロールの位置
        self.editor.set_show_whitespace(self.config["show_whitespace"])
        self._activity = _ActivityFilter(self._touch_activity)
        QApplication.instance().installEventFilter(self._activity)

        self.gate.submitted.connect(self._on_gate_submit)
        self.gate.chooseFile.connect(self.choose_vault_file)

        if config["geometry"]:
            self.restoreGeometry(QByteArray.fromBase64(config["geometry"].encode("ascii")))
        if config["splitter"]:
            self.splitter.restoreState(QByteArray.fromBase64(config["splitter"].encode("ascii")))

        self._start()
        apply_pointer_cursors(self)

    # ================================================================ 画面を組む

    def _build_work(self) -> QWidget:
        page = QWidget()

        # 上の行: 新しいメモ・検索欄
        self.new_btn = QPushButton("＋ 新しいメモ")
        self.new_btn.setObjectName("primary")
        self.new_btn.setToolTip("Ctrl+N")
        self.search_edit = QLineEdit(placeholderText="全部のメモから検索（タイトル・本文・案件・カテゴリ）  例: サーバ -旧 \"API キー\"")
        self.search_edit.setObjectName("search")
        self.search_edit.setClearButtonEnabled(True)
        self.search_help_btn = QPushButton("検索の書き方")
        self.clear_filters_btn = QPushButton("絞り込みを解除")
        # 一覧と絞り込みは必要なときだけ出す。閉じているあいだはエディタが幅いっぱいになる
        self.list_btn = QPushButton("☰ 一覧")
        self.list_btn.setCheckable(True)
        self.list_btn.setToolTip("一覧と絞り込みを出す・隠す（Ctrl+E で出して検索欄へ、Esc で隠す）")
        top = QHBoxLayout()
        top.addWidget(self.list_btn)
        top.addWidget(self.new_btn)
        top.addWidget(self.search_edit, 1)
        top.addWidget(self.search_help_btn)
        top.addWidget(self.clear_filters_btn)

        # タブ
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDocumentMode(True)
        self.tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.add_cat_btn = QPushButton("＋ カテゴリ")
        self.add_cat_btn.setToolTip("タブを足す。タブを右クリックで名前の変更・並べ替え・削除")
        tabrow = QHBoxLayout()
        tabrow.addWidget(self.tabs, 1)
        tabrow.addWidget(self.add_cat_btn)

        # タブの 2 段目: 選んだカテゴリのメモ。1 クリックで開く（一覧を出さずに済む、2026-12-29）
        self.note_tabs = QTabBar()
        self.note_tabs.setObjectName("notetabs")
        self.note_tabs.setExpanding(False)
        self.note_tabs.setDrawBase(False)
        self.note_tabs.setUsesScrollButtons(True)
        self.note_tabs_empty = QLabel("このカテゴリにメモはありません")
        self.note_tabs_empty.setObjectName("hint")
        self.note_tabs.hide()
        self.note_tabs_empty.hide()

        # 左: 絞り込み
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        proj_box = QGroupBox("案件")
        pl = QVBoxLayout(proj_box)
        self.project_list = QListWidget()
        self.project_list.setToolTip("チェックした案件のどれかに当てはまるメモを出します。何も付けなければ絞りません")
        pbtns = QHBoxLayout()
        self.proj_clear_btn = QPushButton("チェックを外す")
        self.proj_rename_btn = QPushButton("名前を変える…")
        pbtns.addWidget(self.proj_clear_btn)
        pbtns.addWidget(self.proj_rename_btn)
        pl.addWidget(self.project_list)
        pl.addLayout(pbtns)

        month_box = QGroupBox("年月")
        ml = QVBoxLayout(month_box)
        self.month_list = QListWidget()
        self.month_list.setToolTip("メモの日付の年月。チェックした月のどれかに当てはまるメモを出します")
        self.month_clear_btn = QPushButton("チェックを外す")
        ml.addWidget(self.month_list)
        ml.addWidget(self.month_clear_btn)

        range_box = QGroupBox("期間・その他")
        rl = QGridLayout(range_box)
        self.range_box = QCheckBox("期間で絞る")
        self.date_from = QDateEdit(calendarPopup=True, displayFormat="yyyy-MM-dd")
        self.date_to = QDateEdit(calendarPopup=True, displayFormat="yyyy-MM-dd")
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        self.date_to.setDate(QDate.currentDate())
        self.secret_only = QCheckBox("シークレットだけ")
        self.pinned_only = QCheckBox("ピン留めだけ")
        rl.addWidget(self.range_box, 0, 0, 1, 2)
        rl.addWidget(QLabel("から"), 1, 0)
        rl.addWidget(self.date_from, 1, 1)
        rl.addWidget(QLabel("まで"), 2, 0)
        rl.addWidget(self.date_to, 2, 1)
        rl.addWidget(self.secret_only, 3, 0, 1, 2)
        rl.addWidget(self.pinned_only, 4, 0, 1, 2)
        rl.addWidget(QLabel("検索する所:"), 5, 0, 1, 2)
        self.in_title = QCheckBox("タイトル", checked=True)
        self.in_body = QCheckBox("本文", checked=True)
        self.in_project = QCheckBox("案件", checked=True)
        self.in_category = QCheckBox("カテゴリ", checked=True)
        rl.addWidget(self.in_title, 6, 0)
        rl.addWidget(self.in_body, 6, 1)
        rl.addWidget(self.in_project, 7, 0)
        rl.addWidget(self.in_category, 7, 1)

        sl.addWidget(proj_box, 3)
        sl.addWidget(month_box, 3)
        sl.addWidget(range_box, 0)

        # 中央: 一覧
        mid = QWidget()
        mdl = QVBoxLayout(mid)
        mdl.setContentsMargins(0, 0, 0, 0)
        self.count_label = QLabel()
        self.count_label.setObjectName("chip")
        self.empty_trash_btn = QPushButton("ゴミ箱を空にする")
        self.empty_trash_btn.setObjectName("danger")
        open_hint = QLabel("クリックで右に表示 ／ ダブルクリック・Enter で開いて一覧を閉じる")
        open_hint.setObjectName("hint")
        crow = QHBoxLayout()
        crow.addWidget(self.count_label)
        crow.addWidget(open_hint)
        crow.addStretch(1)
        crow.addWidget(self.empty_trash_btn)
        self.model = NotesModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setMouseTracking(True)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        for col, w in enumerate((36, 86, 80, 90, 150)):
            self.table.setColumnWidth(col, w)
        # 開いているメモが絞り込みで一覧に出ていないときのお知らせ（押せない札＋押せるボタン）
        self.hidden_banner = QFrame()
        self.hidden_banner.setObjectName("notice")
        hb = QHBoxLayout(self.hidden_banner)
        hb.setContentsMargins(8, 4, 4, 4)
        self.hidden_label = QLabel()
        self.hidden_label.setWordWrap(True)
        self.hidden_clear_btn = QPushButton("絞り込みを解除")
        hb.addWidget(self.hidden_label, 1)
        hb.addWidget(self.hidden_clear_btn)
        self.hidden_banner.hide()
        mdl.addLayout(crow)
        mdl.addWidget(self.hidden_banner)
        mdl.addWidget(self.table, 1)

        # 右: エディタ
        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        self.meta = QWidget()
        g = QGridLayout(self.meta)
        g.setContentsMargins(0, 0, 0, 0)
        self.title_edit = QLineEdit(placeholderText="タイトル（空なら本文の 1 行目）")
        self.title_edit.setStyleSheet("font-size: 12pt; font-weight: bold;")
        self.cat_combo = QComboBox()
        self.proj_combo = QComboBox(editable=True)
        self.proj_combo.lineEdit().setPlaceholderText("案件（自由に入力）")
        self.proj_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.date_edit = QDateEdit(calendarPopup=True, displayFormat="yyyy-MM-dd")
        self.secret_box = QCheckBox("シークレット")
        self.secret_box.setToolTip("開いたときに中身を伏せ、一覧にも本文を出しません")
        self.pin_box = QCheckBox("ピン留め")
        self.vertical_box = QCheckBox("縦書き")
        self.vertical_box.setToolTip("このメモを縦書きで表示します。直すときは「編集」で横書きのエディタに切り替えます")
        self.mode_btn = QPushButton("編集")
        self.mode_btn.setToolTip("縦書きの表示と、横書きのエディタを切り替える（Ctrl+T）")
        self.history_btn = QPushButton("履歴")
        self.history_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView))
        self.history_btn.setToolTip("このメモの前の版を見る・戻す（Ctrl+Shift+H）")
        self.trash_btn = QPushButton("ゴミ箱へ")
        self.trash_btn.setObjectName("danger")
        self.restore_btn = QPushButton("元に戻す")
        self.purge_btn = QPushButton("完全に削除")
        self.purge_btn.setObjectName("danger")
        g.addWidget(self.title_edit, 0, 0, 1, 8)
        g.addWidget(QLabel("カテゴリ"), 1, 0)
        g.addWidget(self.cat_combo, 1, 1)
        g.addWidget(QLabel("案件"), 1, 2)
        g.addWidget(self.proj_combo, 1, 3)
        g.addWidget(QLabel("日付"), 1, 4)
        g.addWidget(self.date_edit, 1, 5)
        g.setColumnStretch(3, 1)
        flags = QHBoxLayout()
        flags.addWidget(self.secret_box)
        flags.addWidget(self.pin_box)
        flags.addWidget(self.vertical_box)
        flags.addWidget(self.mode_btn)
        flags.addStretch(1)
        flags.addWidget(self.restore_btn)
        flags.addWidget(self.purge_btn)
        flags.addWidget(self.history_btn)
        flags.addWidget(self.trash_btn)
        g.addLayout(flags, 2, 0, 1, 8)

        self.editor = TextEditor()
        self.editor.setFont(monospace_font(self.config["font_px"]))
        self.editor.setTabStopDistance(self.editor.column_width() * 4)
        self.editor.set_ruler(self.config["ruler"], self.config["ruler_columns"])
        self.editor.setLineWrapMode(
            TextEditor.LineWrapMode.WidgetWidth if self.config["word_wrap"] else TextEditor.LineWrapMode.NoWrap
        )
        self.findbar = FindBar(self.editor)

        self.cover = QFrame()
        self.cover.setObjectName("cover")
        cl = QVBoxLayout(self.cover)
        cl.addStretch(1)
        msg = QLabel("シークレットのメモです。中身は伏せてあります。")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reveal_btn = QPushButton("中身を表示する (Ctrl+R)")
        self.reveal_btn.setObjectName("primary")
        cl.addWidget(msg)
        brow = QHBoxLayout()
        brow.addStretch(1)
        brow.addWidget(self.reveal_btn)
        brow.addStretch(1)
        cl.addLayout(brow)
        cl.addStretch(2)

        self.placeholder = QLabel("左の一覧からメモを選ぶか、「＋ 新しいメモ」で作ります。")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setObjectName("hint")

        self.body_stack = QStackedWidget()
        self.body_stack.addWidget(self.placeholder)  # 0
        self.body_stack.addWidget(self.editor)  # 1
        self.body_stack.addWidget(self.cover)  # 2
        self.vview = VerticalView()
        self.vview.set_font_px(self.config["font_px"])
        self.vview.set_upright(not self.config["vertical_rotate_latin"])
        self.body_stack.addWidget(self.vview)  # 3
        rlay.addWidget(self.meta)
        rlay.addWidget(self.findbar)
        rlay.addWidget(self.body_stack, 1)

        self.splitter = QSplitter()
        self.side_panel = side
        self.list_panel = mid
        self.splitter.addWidget(side)
        self.splitter.addWidget(mid)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 2)
        self.splitter.setSizes([220, 700, 560])

        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 8, 8, 4)
        lay.addLayout(top)
        lay.addLayout(tabrow)
        lay.addWidget(self.note_tabs)
        lay.addWidget(self.note_tabs_empty)
        lay.addWidget(self.splitter, 1)

        # ---- つなぐ
        self.new_btn.clicked.connect(self.new_note)
        self.search_edit.textChanged.connect(self.refilter)
        self.search_edit.textEdited.connect(lambda _: self.set_list_visible(True))
        self.search_edit.returnPressed.connect(self.open_selected)
        self.list_btn.toggled.connect(self.set_list_visible)
        self.table.doubleClicked.connect(lambda _: self.open_selected())
        QShortcut(QKeySequence(Qt.Key.Key_Return), self.table, self.open_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key.Key_Enter), self.table, self.open_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        for w in (self.search_edit, self.side_panel, self.list_panel):
            QShortcut(QKeySequence(Qt.Key.Key_Escape), w, lambda: self.set_list_visible(False, focus=True),
                      context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.search_help_btn.clicked.connect(lambda: QMessageBox.information(self, "検索の書き方", SEARCH_HELP))
        self.clear_filters_btn.clicked.connect(self.clear_filters)
        self.hidden_clear_btn.clicked.connect(self.clear_filters)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tabs.tabBarDoubleClicked.connect(self._rename_tab_at)
        self.tabs.customContextMenuRequested.connect(self._tab_menu)
        self.add_cat_btn.clicked.connect(self.add_category)
        # クリックは tabBarClicked で受ける（選択中のタブを押しても currentChanged は出ない）。
        # currentChanged は矢印キーとホイールの分
        self.note_tabs.tabBarClicked.connect(self._on_note_tab_clicked)
        self.note_tabs.currentChanged.connect(self._load_note_tab)
        self.project_list.itemChanged.connect(lambda _: self.refilter())
        self.month_list.itemChanged.connect(lambda _: self.refilter())
        self.proj_clear_btn.clicked.connect(lambda: self._uncheck(self.project_list))
        self.month_clear_btn.clicked.connect(lambda: self._uncheck(self.month_list))
        self.proj_rename_btn.clicked.connect(self.rename_project)
        for w in (self.range_box, self.secret_only, self.pinned_only,
                  self.in_title, self.in_body, self.in_project, self.in_category):
            w.toggled.connect(lambda _=False: self.refilter())
        self.date_from.dateChanged.connect(lambda _: self.range_box.isChecked() and self.refilter())
        self.date_to.dateChanged.connect(lambda _: self.range_box.isChecked() and self.refilter())
        self.table.selectionModel().currentRowChanged.connect(self._on_row_changed)
        self.table.customContextMenuRequested.connect(self._row_menu)
        self.empty_trash_btn.clicked.connect(self.empty_trash)

        self.title_edit.textEdited.connect(self._on_title)
        self.editor.textChanged.connect(self._on_body)
        self.editor.cursorPositionChanged.connect(self._update_pos)
        self.cat_combo.activated.connect(self._on_category_combo)
        self.proj_combo.currentTextChanged.connect(self._on_project)
        self.proj_combo.lineEdit().editingFinished.connect(self._rebuild_side_lists)
        self.date_edit.dateChanged.connect(self._on_date)
        self.secret_box.toggled.connect(self._on_secret)
        self.pin_box.toggled.connect(self._on_pin)
        self.vertical_box.toggled.connect(self._on_vertical)
        self.mode_btn.clicked.connect(self.toggle_vertical_edit)
        self.vview.editRequested.connect(self._edit_at)
        self.vview.linkActivated.connect(self._open_link)
        self.editor.linkActivated.connect(self._open_link)
        self.vview.zoomRequested.connect(lambda d: self.editor.set_font_px(self.editor.font_px() + 2 * d))
        self.trash_btn.clicked.connect(self.trash_current)
        self.history_btn.clicked.connect(self.show_history)
        self.restore_btn.clicked.connect(self.restore_current)
        self.purge_btn.clicked.connect(self.purge_current)
        self.reveal_btn.clicked.connect(self.reveal)
        self.findbar.message.connect(lambda m: self.status.showMessage(m, 4000))
        self.editor.zoomChanged.connect(self._on_zoom)
        return page

    def _build_menus(self) -> None:
        mb = self.menuBar()

        def act(menu: QMenu, text: str, slot, shortcut=None, checkable=False) -> QAction:
            a = QAction(text, self)
            if shortcut is not None:
                a.setShortcuts(QKeySequence.keyBindings(shortcut) if isinstance(shortcut, QKeySequence.StandardKey)
                               else [QKeySequence(shortcut)])
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            menu.addAction(a)
            self.addAction(a)
            return a

        f = mb.addMenu("ファイル(&F)")
        act(f, "新しいメモ", self.new_note, "Ctrl+N")
        act(f, "保存", self.save_now, "Ctrl+S")
        f.addSeparator()
        act(f, "ロック", self.lock, "Ctrl+L")
        act(f, "パスワードの変更…", self.change_password)
        self.remember_act = act(f, "この PC では起動時にパスワードを聞かない", self.toggle_remember, checkable=True)
        self.remember_act.setEnabled(dpapi.available())
        act(f, "自動ロックまでの時間…", self.set_auto_lock)
        f.addSeparator()
        act(f, "別の保管庫を開く・作る…", self.choose_vault_file)
        act(f, "保管庫のフォルダを開く", self.open_vault_folder)
        act(f, "平文でエクスポート（JSON）…", self.export_plain)
        f.addSeparator()
        act(f, "終了", self.close, "Ctrl+Q")

        e = mb.addMenu("編集(&E)")
        act(e, "元に戻す", self._on_editor(lambda: self.editor.undo()), None)
        act(e, "やり直し", self._on_editor(lambda: self.editor.redo()), None)
        e.addSeparator()
        act(e, "検索", lambda: self._open_find(False), "Ctrl+F")
        act(e, "置換", lambda: self._open_find(True), "Ctrl+H")
        act(e, "次を検索", self.findbar.find_next, "F3")
        act(e, "前を検索", self.findbar.find_prev, "Shift+F3")
        act(e, "行へ移動…", self.go_to_line, "Ctrl+G")
        e.addSeparator()
        act(e, "行の複製", self._on_editor(self.editor.duplicate_lines), "Ctrl+D")
        act(e, "行の削除", self._on_editor(self.editor.delete_lines), "Ctrl+Shift+K")
        act(e, "日時の挿入", self._on_editor(self.editor.insert_datetime), "F5")
        e.addSeparator()
        act(e, "一覧を出して検索欄へ", self.focus_search, "Ctrl+E")

        v = mb.addMenu("表示(&V)")
        self.wrap_act = act(v, "右端で折り返す", self.toggle_wrap, None, checkable=True)
        self.wrap_act.setChecked(self.config["word_wrap"])
        act(v, "文字を大きく", lambda: self.editor.set_font_px(self.editor.font_px() + 2),
            QKeySequence.StandardKey.ZoomIn)
        act(v, "文字を小さく", lambda: self.editor.set_font_px(self.editor.font_px() - 2),
            QKeySequence.StandardKey.ZoomOut)
        act(v, "元の大きさ", lambda: self.editor.set_font_px(DEFAULT_PX), "Ctrl+0")
        v.addSeparator()
        self.ws_act = act(v, "空白を表示", self.toggle_whitespace, None, checkable=True)
        self.ws_act.setChecked(self.config["show_whitespace"])
        self.ws_act.setToolTip("全角スペースは点線の四角、タブは矢印、行末の空白は薄い赤")
        self.ruler_act = act(v, "目盛りを表示", self.toggle_ruler, None, checkable=True)
        self.ruler_act.setChecked(self.config["ruler"])
        act(v, "縦線の位置（n 文字目）…", self.set_ruler_columns)
        self.rotate_latin_act = act(v, "縦書きの半角を寝かせる", self.toggle_rotate_latin, None, checkable=True)
        self.rotate_latin_act.setChecked(self.config["vertical_rotate_latin"])
        v.addSeparator()
        act(v, "次のタブ", lambda: self._step_tab(1), "Ctrl+PgDown")
        act(v, "前のタブ", lambda: self._step_tab(-1), "Ctrl+PgUp")

        n = mb.addMenu("メモ(&M)")
        act(n, "複製", self.duplicate_note, "Ctrl+Shift+D")
        act(n, "ピン留めの切り替え", lambda: self.current and self.pin_box.toggle(), "Ctrl+P")
        act(n, "シークレットの中身を表示", self.reveal, "Ctrl+R")
        act(n, "縦書きの切り替え", lambda: self.current and self.vertical_box.toggle())
        act(n, "縦書きの表示と編集の切り替え", self.toggle_vertical_edit, "Ctrl+T")
        act(n, "履歴…", self.show_history, "Ctrl+Shift+H")
        act(n, "ゴミ箱へ", self.trash_current)

        h = mb.addMenu("ヘルプ(&H)")
        act(h, "検索の書き方", lambda: QMessageBox.information(self, "検索の書き方", SEARCH_HELP))
        act(h, "キーの一覧", lambda: QMessageBox.information(self, "キーの一覧", KEYS_HELP))
        h.addSeparator()
        act(h, "バージョン情報", self.show_about)
        self.menus_needing_vault = [e, v, n]

    # ================================================================ 開く・ロック

    # ---- 保管庫のロック（同じ保管庫を 2 つの MesserText で開かせない） --------

    def _acquire_lock(self) -> bool:
        if self.vault_lock is not None and self.vault_lock.path == lock_path(self.vault_path):
            return True
        self._release_lock()
        lock = VaultLock(self.vault_path)
        try:
            lock.acquire()
        except VaultBusy:
            return False
        self.vault_lock = lock
        return True

    def _release_lock(self) -> None:
        if self.vault_lock is not None:
            self.vault_lock.release()
            self.vault_lock = None

    def bring_to_front(self) -> None:
        """2 つ目の起動から呼ばれる。"""
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def _start(self) -> None:
        self.vault = None
        self.current = None
        self.model.set_hits([])
        self._rebuild_note_tabs()
        path = self.vault_path
        if not self._acquire_lock():
            self._show_gate("unlock" if path.exists() else "create")
            self.gate.show_error(BUSY_MESSAGE)
            return
        if path.exists():
            key = self.config.recall_key(path)
            if key:
                try:
                    self._enter(Vault.open_with_key(path, key))
                    return
                except (crypto.WrongPassword, crypto.NotAVault, OSError, ValueError):
                    self.config.forget_key(path)
            self._show_gate("unlock")
        else:
            self._show_gate("create")

    def _show_gate(self, mode: str, locked: bool = False) -> None:
        for m in self.menus_needing_vault:
            m.setEnabled(False)
        self.gate.setup(mode, self.vault_path, dpapi.available(),
                        self.config.is_remembered(self.vault_path), locked=locked)
        self.stack.setCurrentWidget(self.gate)
        self.setWindowTitle(f"MesserText {version.__version__}")

    def _on_gate_submit(self, password: str, remember: bool) -> None:
        locked = self.gate.locked
        if not self._acquire_lock():
            self.gate.show_error(BUSY_MESSAGE)
            return
        if self.gate.recall:
            key = self.config.recall_key(self.vault_path)
            try:
                if key is None:
                    raise crypto.WrongPassword("記憶した鍵を取り出せません")
                self._enter(Vault.open_with_key(self.vault_path, key))
            except (crypto.WrongPassword, crypto.NotAVault, OSError, ValueError):
                # 記憶が使えない（パスワードを別の PC で変えた等）。記憶を消してパスワードで開く
                self.config.forget_key(self.vault_path)
                self._show_gate("unlock", locked=True)
                self.gate.show_error("記憶した鍵では開けませんでした。パスワードを入れてください")
            return
        try:
            if self.gate.mode == "create":
                vault = Vault.create(self.vault_path, password)
            else:
                vault = Vault.open(self.vault_path, password)
        except crypto.WrongPassword:
            self.gate.show_error("パスワードが違います")
            return
        except crypto.NotAVault as exc:
            self.gate.show_error(str(exc))
            return
        except (OSError, ValueError) as exc:
            self.gate.show_error(f"開けませんでした: {exc}")
            return
        if not locked and dpapi.available():
            if remember:
                self.config.remember_key(self.vault_path, vault.key)
            else:
                self.config.forget_key(self.vault_path)
        self._enter(vault)

    def _enter(self, vault: Vault) -> None:
        self.vault = vault
        self._load_cursors()
        if self.remember_path:
            self.config["vault_path"] = str(self.vault_path)
            self.config.save()
        self.remember_act.setChecked(self.config.is_remembered(self.vault_path))
        for m in self.menus_needing_vault:
            m.setEnabled(True)
        self._touch_activity()
        self.stack.setCurrentWidget(self.work)
        self.setWindowTitle(f"MesserText {version.__version__} — {self.vault_path.name}")
        self._rebuild_tabs()
        self._rebuild_category_combo()
        self._rebuild_side_lists()
        self.refilter()
        self._set_saved_label()
        # 開いたら、最後に更新したメモをエディタに出して一覧は隠す（メモが無ければ一覧を出す）
        live = self.vault.live_notes()
        if live:
            # 更新時刻は秒単位なので、同じ秒なら後から足したもの
            last = max(enumerate(live), key=lambda p: (p[1].updated, p[0]))[1]
            row = self.model.row_of(last.id)
            if row >= 0:
                self.table.selectRow(row)
            if self.current is not last:
                self._load_note(last)
            self.set_list_visible(False, focus=True)
        else:
            self.set_list_visible(True)
            self.search_edit.setFocus()

    # ================================================================ 一覧の出し入れ

    def set_list_visible(self, on: bool, focus: bool = False) -> None:
        """一覧と絞り込みを出す・隠す。開いているメモが無いときは隠さない（編集するものが無い）。"""
        if not on and self.current is None:
            on = True
        opening = on and not self.list_panel.isVisibleTo(self)
        self.side_panel.setVisible(on)
        self.list_panel.setVisible(on)
        if opening and self.vault:
            # 隠しているあいだに案件・日付などを書き換えたかもしれないので作り直す。
            # 検索語があっても、開いているメモを先頭のメモに替えない
            self._keep_current = True
            try:
                self._rebuild_side_lists()
                self.refilter()
            finally:
                self._keep_current = False
        self.list_btn.blockSignals(True)
        self.list_btn.setChecked(on)
        self.list_btn.blockSignals(False)
        if not focus:
            return
        if on:
            self.search_edit.setFocus()
        else:
            self._focus_body()

    def _focus_body(self) -> None:
        w = self.body_stack.currentWidget()
        if w is self.cover:
            self.reveal_btn.setFocus()
        elif w is self.vview:
            self.vview.setFocus()
        else:
            self.editor.setFocus()

    def focus_search(self) -> None:
        self.set_list_visible(True)
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def open_selected(self) -> None:
        """一覧で選んでいるメモ（無ければ先頭）を開き、一覧を閉じて編集に移る。"""
        if not self.vault or not self.model.hits:
            return
        idx = self.table.currentIndex()
        row = idx.row() if idx.isValid() else 0
        note = self.model.hits[row].note
        if note is not self.current:
            self.table.selectRow(row)  # _on_row_changed で読み込む
            if note is not self.current:
                self._load_note(note)
        self.set_list_visible(False, focus=True)

    def lock(self) -> None:
        if not self.vault:
            return
        self.save_now()
        self._save_cursors()
        self.findbar.close_bar()
        self._load_note(None)
        self._drop_docs()  # ロック中に中身を持ち続けない
        self.model.set_hits([])
        self.vault = None
        self._rebuild_note_tabs()  # 題を画面の部品に残さない
        self._show_gate("unlock", locked=True)

    def _touch_activity(self) -> None:
        self._last_activity = time.monotonic()

    def _check_idle(self) -> None:
        minutes = self.config["auto_lock_minutes"]
        if self.vault and minutes and time.monotonic() - self._last_activity > minutes * 60:
            self.lock()
            self.status.showMessage("しばらく操作が無かったのでロックしました")

    def show_about(self) -> None:
        text = version.long_text() + f"\n\n保管庫: {self.vault_path}\n設定: {self.config.path}"
        QMessageBox.about(self, "バージョン情報", text)

    def set_auto_lock(self) -> None:
        val, ok = QInputDialog.getInt(self, "自動ロック", "操作が無いときにロックするまでの分（0 でロックしない）",
                                      self.config["auto_lock_minutes"], 0, 1440)
        if ok:
            self.config["auto_lock_minutes"] = val
            self.config.save()

    def change_password(self) -> None:
        if not self.vault:
            return
        dlg = ChangePasswordDialog(self)
        apply_pointer_cursors(dlg)
        while dlg.exec():
            if not hmac.compare_digest(crypto.derive_key(dlg.current.text(), self.vault.params), self.vault.key):
                dlg.error.setText("いまのパスワードが違います")
                continue
            self.save_now()
            self.vault.change_password(dlg.new.text())
            if self.config.is_remembered(self.vault_path):
                self.config.remember_key(self.vault_path, self.vault.key)
            self._set_saved_label()
            QMessageBox.information(self, "パスワードの変更", "パスワードを変えました。\n"
                                    "古いパスワードで暗号化した予備（.bak1〜）は、古いパスワードで開けます。")
            return

    def toggle_remember(self, on: bool) -> None:
        if not self.vault:
            return
        if on:
            self.config.remember_key(self.vault_path, self.vault.key)
            self.status.showMessage("次からは、この PC のこのユーザーではパスワード無しで開きます", 5000)
        else:
            self.config.forget_key(self.vault_path)
            self.status.showMessage("記憶を消しました。次からは起動時にパスワードを聞きます", 5000)

    def choose_vault_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "保管庫のファイル（既存を選ぶと開き、新しい名前なら作ります）",
            str(self.vault_path), "MesserText 保管庫 (*.messer);;すべてのファイル (*)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return
        if self.vault:
            self.save_now()
            self._save_cursors()
        self._load_note(None)
        self._drop_docs()
        self._release_lock()
        self.vault_path = Path(path)
        self.remember_path = True  # メニューで選んだものは次の起動でも開く
        self._start()

    def open_vault_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.vault_path.parent)))

    def export_plain(self) -> None:
        if not self.vault:
            return
        ok = QMessageBox.warning(
            self, "平文でエクスポート",
            "シークレットも含めて、暗号化していない JSON に書き出します。\n"
            "書き出したファイルは、使い終わったら消してください。続けますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if ok != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getSaveFileName(self, "書き出し先", "messertext-export.json", "JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(self.vault.to_dict(), ensure_ascii=False, indent=2),
                                  encoding="utf-8", newline="\n")
            self.status.showMessage(f"{path} に書き出しました", 5000)

    # ================================================================ 保存

    def schedule_save(self) -> None:
        self.save_label.setText("未保存")
        self.save_timer.start()

    def save_now(self) -> None:
        self.save_timer.stop()
        if self.vault and self.vault.dirty:
            try:
                merged = self.vault.save()
            except VaultReplaced:
                self._on_vault_replaced()
                return
            except OSError as exc:
                self.save_label.setText("保存に失敗")
                QMessageBox.critical(self, "保存に失敗", f"保存できませんでした。\n{exc}")
                return
            if merged:
                self._apply_merge(merged)
        self._set_saved_label()

    # ---- 外での書き換え ---------------------------------------------------

    def _check_disk(self) -> None:
        """保管庫が外で書き換えられていたら取り込む。手元に未保存の変更があれば、保存のときに合流する。"""
        if not self.vault or self.save_timer.isActive():
            return
        try:
            if not self.vault.disk_changed():
                return
            if self.vault.dirty:
                self.save_now()
                return
            merged = self.vault.merge_from_disk()
        except VaultReplaced:
            self._on_vault_replaced()
            return
        except OSError:
            return  # 同期ソフトが書いている途中など。次の回に見る
        self._apply_merge(merged)
        if self.vault.dirty:
            self.schedule_save()

    def _apply_merge(self, res) -> None:
        cur = self.current
        if cur is not None and cur.id in res.removed_ids:
            self._load_note(None)
        elif cur is not None and cur.id in res.changed_ids:
            self._load_note(cur)  # 外の中身は元に戻せる形で入り、カーソル位置も戻る
        self._drop_docs(keep={n.id for n in self.vault.notes})
        self._rebuild_tabs()
        self._rebuild_category_combo()
        self._rebuild_side_lists()
        self.refilter()
        n = len(res.changed_ids | res.removed_ids)
        if n or res.conflicts:
            self.status.showMessage(f"別の場所での変更を取り込みました（{n} 件）", 8000)
        if res.conflicts:
            names = "\n".join(f"・{c.display_title}" for c in res.conflicts)
            QMessageBox.warning(
                self, "競合",
                "同じメモが、ここと別の場所の両方で書き換えられていました。\n"
                "別の場所の内容を採り、ここでの内容は次の別のメモとして残しました（どちらも消していません）。\n\n"
                + names)

    def _on_vault_replaced(self) -> None:
        """手元の鍵で読めない形に置き換わった。上書きせず、手元の内容を別のファイルに逃がす。"""
        self.save_timer.stop()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = self.vault_path.with_name(f"{self.vault_path.stem}.競合-{stamp}{self.vault_path.suffix}")
        saved = ""
        try:
            self.vault.save_as(dest)
            saved = f"\n\nここでの内容は上書きせず、次のファイルに残しました（今までのパスワードで開けます）。\n{dest}"
        except OSError as exc:
            saved = f"\n\nここでの内容を別のファイルに残せませんでした: {exc}"
        self._load_note(None)
        self._drop_docs()
        self.model.set_hits([])
        self.vault = None
        self._rebuild_note_tabs()
        self._show_gate("unlock")
        QMessageBox.critical(
            self, "保管庫が置き換えられました",
            "保管庫が別の場所でパスワードを変えられたか、別のファイルに置き換えられました。" + saved
            + "\n\n新しいパスワードで開き直してください。")

    def _set_saved_label(self) -> None:
        self.save_label.setText("保存済み" if self.vault and not self.vault.dirty else "未保存")

    def closeEvent(self, event) -> None:
        self.save_now()
        if self.vault and self.vault.dirty:
            r = QMessageBox.question(self, "保存されていません", "保存に失敗したまま終わりますか？")
            if r != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.config["geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
        # 一覧を隠したまま保存すると幅が 0 で残るので、出してから幅を記録する
        self.side_panel.setVisible(True)
        self.list_panel.setVisible(True)
        self.config["splitter"] = bytes(self.splitter.saveState().toBase64()).decode("ascii")
        if self.vault:
            self._save_cursors()
        self.config.save()
        self._release_lock()
        super().closeEvent(event)

    # ================================================================ タブ（カテゴリ）

    def _tab_key(self, index: int | None = None) -> str:
        i = self.tabs.currentIndex() if index is None else index
        return self.tabs.tabData(i) if i >= 0 else TAB_ALL

    def _rebuild_tabs(self, select: str | None = None) -> None:
        keep = select if select is not None else (self._tab_key() if self.tabs.count() else TAB_ALL)
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        live = self.vault.live_notes()
        counts: dict[str, int] = {}
        for n in live:
            counts[n.category] = counts.get(n.category, 0) + 1
        self.tabs.addTab(f"すべて ({len(live)})")
        self.tabs.setTabData(0, TAB_ALL)
        for c in self.vault.categories:
            i = self.tabs.addTab(f"{c} ({counts.get(c, 0)})")
            self.tabs.setTabData(i, c)
        i = self.tabs.addTab(f"ゴミ箱 ({len(self.vault.trashed_notes())})")
        self.tabs.setTabData(i, TAB_TRASH)
        self.tabs.setTabTextColor(i, QColor("#8a5a00"))
        target = 0
        for i in range(self.tabs.count()):
            if self.tabs.tabData(i) == keep:
                target = i
        self.tabs.setCurrentIndex(target)
        self.tabs.blockSignals(False)
        # 窓を出す前（記憶した鍵で起動したとき）に作り直すと、レイアウトが高さ 0 のまま残り
        # タブが見えなくなった（2026-10-26）。高さを計り直させる
        self.tabs.updateGeometry()
        self._update_trash_ui()
        self._rebuild_note_tabs()

    def _refresh_tab_counts(self) -> None:
        if self.vault:
            self._rebuild_tabs()

    def _on_tab_changed(self, _i: int) -> None:
        self._update_trash_ui()
        self._rebuild_side_lists()
        self.refilter()
        if not self._in_category():
            self.set_list_visible(True)  # カテゴリなら 2 段目のタブから開けるので、一覧は出さない

    # ---- 2 段目: カテゴリのメモのタブ --------------------------------------

    def _in_category(self) -> bool:
        return self.vault is not None and self._tab_key() not in (TAB_ALL, TAB_TRASH)

    def _rebuild_note_tabs(self) -> None:
        """選んだカテゴリのメモを全部出す。絞り込みは掛けない（一覧を隠していると、絞り込みで
        消えたことに気づけない）。順はピン留め → 日付 → 足した順の新しいもの。更新時刻では
        並べない（書くたびにタブが動く）。"""
        bar = self.note_tabs
        on = self._in_category()
        notes = [n for n in reversed(self.vault.live_notes()) if n.category == self._tab_key()] if on else []
        notes.sort(key=lambda n: n.date, reverse=True)
        notes.sort(key=lambda n: not n.pinned)
        if [n.id for n in notes] != [bar.tabData(i) for i in range(bar.count())]:
            bar.blockSignals(True)
            while bar.count():
                bar.removeTab(bar.count() - 1)
            for n in notes:
                bar.setTabData(bar.addTab(""), n.id)
            bar.blockSignals(False)
        for i, n in enumerate(notes):
            self._label_note_tab(i, n)
        bar.setVisible(bool(notes))
        self.note_tabs_empty.setVisible(on and not notes)
        bar.updateGeometry()
        self._sync_note_tab()

    def _label_note_tab(self, i: int, note: Note) -> None:
        bar = self.note_tabs
        name = note.display_title  # シークレットの本文は出ない
        mark = ("★" if note.pinned else "") + ("鍵 " if note.secret else "")
        text = mark + bar.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, NOTE_TAB_PX)
        text = text.replace("&", "&&")  # & は下線の指定と読まれて消える
        if bar.tabText(i) != text:
            bar.setTabText(i, text)
        bar.setTabToolTip(i, name.replace("&", "&amp;").replace("<", "&lt;"))

    def _sync_note_tab(self) -> None:
        """開いているメモのタブを選ぶ。この段に無ければ、どれも選んでいない見た目にする。"""
        bar = self.note_tabs
        cur = self.current.id if self.current else None
        i = next((i for i in range(bar.count()) if bar.tabData(i) == cur), -1)
        if i >= 0:
            bar.blockSignals(True)
            bar.setCurrentIndex(i)
            bar.blockSignals(False)
        if bar.property("noneOpen") != (i < 0):
            bar.setProperty("noneOpen", i < 0)
            bar.style().unpolish(bar)
            bar.style().polish(bar)

    def _refresh_note(self, note: Note) -> None:
        """題などが変わったメモの、一覧の行とタブの字を直す。"""
        self.model.refresh_note(note.id)
        for i in range(self.note_tabs.count()):
            if self.note_tabs.tabData(i) == note.id:
                self._label_note_tab(i, note)

    def _load_note_tab(self, index: int) -> None:
        if not self.vault or index < 0:
            return
        nid = self.note_tabs.tabData(index)
        note = next((n for n in self.vault.notes if n.id == nid), None)
        if note is None or note is self.current:
            return
        self._load_note(note)
        row = self.model.row_of(note.id)
        sm = self.table.selectionModel()
        sm.blockSignals(True)
        if row >= 0:
            self.table.selectRow(row)
        else:
            self.table.clearSelection()
        sm.blockSignals(False)
        self.table.viewport().update()
        self._update_hidden_banner()
        self._update_term_highlight(jump=True)

    def _on_note_tab_clicked(self, index: int) -> None:
        if index < 0:
            return
        self._load_note_tab(index)
        self.set_list_visible(False, focus=True)

    def _step_tab(self, d: int) -> None:
        if self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + d) % self.tabs.count())

    def _update_trash_ui(self) -> None:
        in_trash = self._tab_key() == TAB_TRASH
        self.empty_trash_btn.setVisible(in_trash)
        self.new_btn.setEnabled(not in_trash)

    def add_category(self) -> None:
        if not self.vault:
            return
        name, ok = QInputDialog.getText(self, "カテゴリを足す", "新しいカテゴリ（タブ）の名前")
        if not ok or not name.strip():
            return
        try:
            self.vault.add_category(name)
        except ValueError as exc:
            QMessageBox.warning(self, "カテゴリ", str(exc))
            return
        self.schedule_save()
        self._rebuild_tabs(select=name.strip())
        self._rebuild_category_combo()
        self.refilter()

    def _rename_tab_at(self, index: int) -> None:
        key = self._tab_key(index)
        if key in (TAB_ALL, TAB_TRASH) or index < 0:
            return
        name, ok = QInputDialog.getText(self, "カテゴリの名前を変える", "新しい名前", text=key)
        if not ok or name.strip() == key:
            return
        try:
            self.vault.rename_category(key, name)
        except ValueError as exc:
            QMessageBox.warning(self, "カテゴリ", str(exc))
            return
        self.schedule_save()
        self._rebuild_tabs(select=name.strip())
        self._rebuild_category_combo()
        self._sync_meta_from_note()
        self.refilter()

    def _tab_menu(self, pos) -> None:
        index = self.tabs.tabAt(pos)
        key = self._tab_key(index)
        if index < 0 or key in (TAB_ALL, TAB_TRASH):
            return
        menu = QMenu(self)
        menu.addAction("名前を変える…", lambda: self._rename_tab_at(index))
        ci = self.vault.categories.index(key)
        a_left = menu.addAction("左へ移す", lambda: self._move_cat(key, ci - 1))
        a_right = menu.addAction("右へ移す", lambda: self._move_cat(key, ci + 1))
        a_left.setEnabled(ci > 0)
        a_right.setEnabled(ci < len(self.vault.categories) - 1)
        menu.addSeparator()
        menu.addAction("このカテゴリを消す…", lambda: self._remove_cat(key))
        menu.exec(self.tabs.mapToGlobal(pos))

    def _move_cat(self, key: str, new_index: int) -> None:
        self.vault.move_category(key, new_index)
        self.schedule_save()
        self._rebuild_tabs(select=key)
        self._rebuild_category_combo()

    def _remove_cat(self, key: str) -> None:
        cnt = sum(1 for n in self.vault.notes if n.category == key)
        msg = f"カテゴリ「{key}」を消します。"
        if cnt:
            msg += f"\n中のメモ {cnt} 件は「{UNCATEGORIZED}」に移します（メモは消えません）。"
        if QMessageBox.question(self, "カテゴリを消す", msg) != QMessageBox.StandardButton.Yes:
            return
        self.vault.remove_category(key)
        self.schedule_save()
        self._rebuild_tabs(select=TAB_ALL)
        self._rebuild_category_combo()
        self._sync_meta_from_note()
        self.refilter()

    def _rebuild_category_combo(self) -> None:
        self.cat_combo.blockSignals(True)
        self.cat_combo.clear()
        self.cat_combo.addItems(self.vault.categories)
        self.cat_combo.blockSignals(False)
        self._sync_meta_from_note()

    # ================================================================ 絞り込み

    def _scope_notes(self) -> list[Note]:
        if not self.vault:
            return []
        return self.vault.trashed_notes() if self._tab_key() == TAB_TRASH else self.vault.live_notes()

    @staticmethod
    def _checked(lst: QListWidget) -> set[str] | None:
        vals = {lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lst.count())
                if lst.item(i).checkState() == Qt.CheckState.Checked}
        return vals or None

    def _uncheck(self, lst: QListWidget) -> None:
        lst.blockSignals(True)
        for i in range(lst.count()):
            lst.item(i).setCheckState(Qt.CheckState.Unchecked)
        lst.blockSignals(False)
        self.refilter()

    def _fill_check_list(self, lst: QListWidget, entries: list[tuple[str, str, int]]) -> None:
        checked = self._checked(lst) or set()
        lst.blockSignals(True)
        lst.clear()
        for value, label, count in entries:
            it = QListWidgetItem(f"{label}  ({count})")
            it.setData(Qt.ItemDataRole.UserRole, value)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if value in checked else Qt.CheckState.Unchecked)
            lst.addItem(it)
        lst.blockSignals(False)

    def _rebuild_side_lists(self) -> None:
        if not self.vault:
            return
        key = self._tab_key()
        notes = self._scope_notes()
        if key not in (TAB_ALL, TAB_TRASH):
            notes = [n for n in notes if n.category == key]
        proj: dict[str, int] = {}
        months: dict[str, int] = {}
        for n in notes:
            proj[n.project] = proj.get(n.project, 0) + 1
            months[n.date[:7]] = months.get(n.date[:7], 0) + 1
        entries = [(p, p, c) for p, c in sorted(proj.items()) if p]
        if search.NO_PROJECT in proj:
            entries.append((search.NO_PROJECT, "(案件なし)", proj[search.NO_PROJECT]))
        self._fill_check_list(self.project_list, entries)
        self._fill_check_list(self.month_list, [(m, m, c) for m, c in sorted(months.items(), reverse=True)])
        # 編集欄の案件の候補
        cur = self.proj_combo.currentText()
        self.proj_combo.blockSignals(True)
        self.proj_combo.clear()
        self.proj_combo.addItems([""] + self.vault.projects())
        self.proj_combo.setEditText(cur)
        self.proj_combo.blockSignals(False)
        comp = QCompleter(self.vault.projects(), self.proj_combo)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.proj_combo.setCompleter(comp)

    def current_filter(self) -> search.Filter:
        key = self._tab_key()
        fields = tuple(f for f, box in (("title", self.in_title), ("body", self.in_body),
                                         ("project", self.in_project), ("category", self.in_category))
                       if box.isChecked()) or ("title", "body")
        return search.Filter(
            text=self.search_edit.text(),
            category=None if key in (TAB_ALL, TAB_TRASH) else key,
            projects=self._checked(self.project_list),
            months=self._checked(self.month_list),
            date_from=self.date_from.date().toString("yyyy-MM-dd") if self.range_box.isChecked() else "",
            date_to=self.date_to.date().toString("yyyy-MM-dd") if self.range_box.isChecked() else "",
            secret_only=self.secret_only.isChecked(),
            pinned_only=self.pinned_only.isChecked(),
            search_in=fields,
        )

    def refilter(self) -> None:
        if not self.vault:
            return
        flt = self.current_filter()
        hits = search.apply(self._scope_notes(), flt)
        keep = self.current.id if self.current else None
        self.model.set_hits(hits)
        self._rebuild_note_tabs()
        total = len(self._scope_notes())
        active = []
        if flt.text.strip():
            active.append("検索")
        if flt.projects is not None:
            active.append("案件")
        if flt.months is not None:
            active.append("年月")
        if flt.date_from:
            active.append("期間")
        if flt.secret_only or flt.pinned_only:
            active.append("その他")
        self.count_label.setText(f"{len(hits)} / {total} 件" + (f"（絞り込み: {'・'.join(active)}）" if active else ""))
        row = self.model.row_of(keep) if keep else -1
        if row < 0 and hits and flt.text.strip() and not self._keep_current:
            row = 0  # 検索したら先頭を開く
        loaded_new = False
        if row >= 0:
            sm = self.table.selectionModel()
            sm.blockSignals(True)
            self.table.selectRow(row)
            sm.blockSignals(False)
            self.table.viewport().update()
            if hits[row].note is not self.current:
                self._load_note(hits[row].note)
                loaded_new = True
        # 開いているメモが絞り込みで外れても、編集中のものは閉じない。代わりに一覧の上で知らせる
        self._update_hidden_banner()
        self._update_term_highlight(jump=loaded_new)

    def _update_hidden_banner(self) -> None:
        note = self.current
        hidden = False
        if note is not None and self.model.row_of(note.id) < 0:
            key = self._tab_key()
            in_scope = (bool(note.deleted) == (key == TAB_TRASH)) and (
                key in (TAB_ALL, TAB_TRASH) or note.category == key)
            hidden = in_scope  # タブ違いではなく、絞り込みで外れている
        if hidden:
            self.hidden_label.setText(f"開いているメモ「{note.display_title}」は、今の絞り込みでは一覧に出ていません。")
        self.hidden_banner.setVisible(hidden)

    def _reset_filter_widgets(self) -> None:
        """検索語と絞り込みをすべて外す（一覧は作り直さない）。"""
        for lst in (self.project_list, self.month_list):
            lst.blockSignals(True)
            for i in range(lst.count()):
                lst.item(i).setCheckState(Qt.CheckState.Unchecked)
            lst.blockSignals(False)
        for w in (self.range_box, self.secret_only, self.pinned_only, self.search_edit):
            w.blockSignals(True)
            w.clear() if w is self.search_edit else w.setChecked(False)
            w.blockSignals(False)

    def clear_filters(self) -> None:
        self._reset_filter_widgets()
        self.refilter()

    def _show_even_if_filtered(self, note: Note) -> None:
        """作ったばかりのメモが絞り込みで一覧に出ないなら、絞り込みを外す（保存済みなのに見えなかった、2026-10-26）。"""
        flt = self.current_filter()
        flt.text = ""
        if not search.apply([note], flt):
            self._reset_filter_widgets()
            self.status.showMessage("新しいメモが一覧に出るよう、絞り込みを外しました", 5000)
        else:
            self.search_edit.blockSignals(True)
            self.search_edit.clear()
            self.search_edit.blockSignals(False)

    def rename_project(self) -> None:
        if not self.vault:
            return
        projects = self.vault.projects()
        if not projects:
            return
        sel = self.project_list.currentItem()
        cur = sel.data(Qt.ItemDataRole.UserRole) if sel else projects[0]
        old, ok = QInputDialog.getItem(self, "案件の名前を変える", "どの案件", projects,
                                       projects.index(cur) if cur in projects else 0, False)
        if not ok:
            return
        new, ok = QInputDialog.getText(self, "案件の名前を変える", f"「{old}」の新しい名前（同じ名前の案件があればまとまります）", text=old)
        if not ok or new.strip() == old:
            return
        n = self.vault.rename_project(old, new)
        self.schedule_save()
        self._rebuild_side_lists()
        self._sync_meta_from_note()
        self.refilter()
        self.status.showMessage(f"{n} 件のメモの案件を変えました", 4000)

    # ================================================================ 一覧

    def _on_row_changed(self, current: QModelIndex, _prev) -> None:
        if not current.isValid():
            return
        note = self.model.hits[current.row()].note
        if self.current is None or note.id != self.current.id:
            self._load_note(note)
            self._update_term_highlight(jump=True)

    def _row_menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        self.table.selectRow(idx.row())
        menu = QMenu(self)
        if self._tab_key() == TAB_TRASH:
            menu.addAction("元に戻す", self.restore_current)
            menu.addAction("完全に削除…", self.purge_current)
        else:
            menu.addAction("複製", self.duplicate_note)
            move = menu.addMenu("カテゴリを移す")
            for c in self.vault.categories:
                move.addAction(c, lambda c=c: self._set_category(c))
            menu.addAction("ゴミ箱へ", self.trash_current)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ================================================================ メモの編集

    def new_note(self) -> None:
        if not self.vault or self._tab_key() == TAB_TRASH:
            return
        key = self._tab_key()
        category = key if key != TAB_ALL else (self.vault.categories[0] if self.vault.categories else UNCATEGORIZED)
        projects = self._checked(self.project_list) or set()
        project = next(iter(projects)) if len(projects) == 1 else ""
        note = self.vault.add_note(category=category, project=project, date=today_iso())
        self.schedule_save()
        self._rebuild_tabs()
        self._rebuild_category_combo()
        # 新しいメモが絞り込みで隠れないよう、検索語は外し、当てはまらない絞り込みも外す
        self._show_even_if_filtered(note)
        self._rebuild_side_lists()  # 今月が年月の一覧に無ければ足す
        self.current = note
        self.refilter()
        self._load_note(note)
        self.set_list_visible(False)
        self.title_edit.setFocus()

    def duplicate_note(self) -> None:
        if not self.current or not self.vault:
            return
        src = self.current
        note = self.vault.add_note(title=(src.title or src.display_title) + " のコピー", body=src.body,
                                   category=src.category, project=src.project, date=today_iso(),
                                   secret=src.secret)
        self.schedule_save()
        self._rebuild_tabs()
        self._show_even_if_filtered(note)
        self._rebuild_side_lists()
        self.current = note
        self.refilter()
        self._load_note(note)
        self.set_list_visible(False)

    # ---- メモごとの文書（元に戻すの履歴）とカーソル位置 --------------------

    def _doc_for(self, note: Note):
        """メモの文書。前に開いていれば同じ文書を使うので、元に戻すの履歴が残る（2026-11-02）。
        外での変更や履歴から戻したときは中身がずれているので、元に戻せる形で入れ替える。"""
        doc = self._docs.get(note.id)
        if doc is None:
            doc = self.editor.make_document(note.body)
            self._docs[note.id] = doc
        elif doc.toPlainText() != note.body:
            c = QTextCursor(doc)
            c.beginEditBlock()
            c.select(QTextCursor.SelectionType.Document)
            c.insertText(note.body)
            c.endEditBlock()
        self._docs.move_to_end(note.id)
        while len(self._docs) > DOC_CACHE_LIMIT:
            _, old = self._docs.popitem(last=False)
            if old is not self.editor.document():
                old.deleteLater()
        return doc

    def _drop_docs(self, keep: set | None = None) -> None:
        """文書を捨てる（ロック・保管庫の切り替え・完全に削除したとき）。keep の id は残す。"""
        for nid in [i for i in self._docs if keep is None or i not in keep]:
            doc = self._docs.pop(nid)
            if doc is self.editor.document():
                self.editor.show_document(self._blank_doc)
            doc.deleteLater()

    def _remember_cursor(self) -> None:
        note = self.current
        if note is None or self.editor.document() is not self._docs.get(note.id):
            return
        c = self.editor.textCursor()
        self._cursors[note.id] = [c.position(), c.anchor(), self.editor.verticalScrollBar().value(),
                                  self.editor.horizontalScrollBar().value()]
        self._cursors.move_to_end(note.id)
        while len(self._cursors) > CURSOR_MEMORY_LIMIT:
            self._cursors.popitem(last=False)

    def _restore_cursor(self, note: Note) -> None:
        saved = self._cursors.get(note.id)
        c = self.editor.textCursor()
        if not saved:
            c.setPosition(0)
            self.editor.setTextCursor(c)
            return
        last = self.editor.document().characterCount() - 1
        pos, anchor, vs, hs = (list(saved) + [0, 0, 0, 0])[:4]
        c.setPosition(max(0, min(anchor, last)))
        c.setPosition(max(0, min(pos, last)), QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(c)
        self.editor.verticalScrollBar().setValue(vs)
        self.editor.horizontalScrollBar().setValue(hs)

    def _load_cursors(self) -> None:
        saved = self.config["cursor_positions"].get(self.config.vault_id(self.vault_path), {})
        self._cursors = OrderedDict(saved)

    def _save_cursors(self) -> None:
        self._remember_cursor()
        allpos = dict(self.config["cursor_positions"])
        allpos[self.config.vault_id(self.vault_path)] = dict(self._cursors)
        self.config["cursor_positions"] = allpos
        self.config.save()

    def _load_note(self, note: Note | None) -> None:
        self._remember_cursor()
        self._loading = True
        try:
            self.current = note
            self._sync_note_tab()
            self._revealed = False
            self._editing = False
            self.meta.setEnabled(note is not None)
            if note is None:
                self.findbar.hide()
                self.title_edit.clear()
                self.editor.show_document(self._blank_doc)
                self.vview.clear()  # ロック中に中身を持ち続けない
                self._update_mode_btn()
                self.body_stack.setCurrentIndex(0)
                self._update_pos()
                return
            self.title_edit.setText(note.title)
            self.editor.show_document(self._doc_for(note))
            self._restore_cursor(note)
            self._sync_meta_from_note()
            in_trash = bool(note.deleted)
            self.trash_btn.setVisible(not in_trash)
            self.restore_btn.setVisible(in_trash)
            self.purge_btn.setVisible(in_trash)
            self.editor.setReadOnly(in_trash)
            self.title_edit.setReadOnly(in_trash)
            self._show_body()
        finally:
            self._loading = False
        if self.findbar.isVisible():
            self.findbar.refresh(move=False)
        self._update_pos()

    def _sync_meta_from_note(self) -> None:
        note = self.current
        if note is None:
            return
        was = self._loading
        self._loading = True
        try:
            if note.category and self.cat_combo.findText(note.category) < 0:
                self.cat_combo.addItem(note.category)
            self.cat_combo.setCurrentText(note.category)
            self.proj_combo.setEditText(note.project)
            self.date_edit.setDate(QDate.fromString(note.date, "yyyy-MM-dd"))
            self.secret_box.setChecked(note.secret)
            self.pin_box.setChecked(note.pinned)
            self.vertical_box.setChecked(note.vertical)
        finally:
            self._loading = was

    def _show_body(self) -> None:
        if self.current is None:
            self.body_stack.setCurrentIndex(0)
        elif self.current.secret and not self._revealed:
            self.body_stack.setCurrentIndex(2)
            self.vview.clear()  # 伏せているあいだは縦書きの表示にも中身を置かない
        elif self.current.vertical and not self._editing:
            self.vview.set_text(self.editor.toPlainText())
            self.body_stack.setCurrentIndex(3)
            self.vview.scroll_to_index(self._cursor_index())
        else:
            self.body_stack.setCurrentIndex(1)
        self._update_mode_btn()

    def _update_mode_btn(self) -> None:
        note = self.current
        self.mode_btn.setVisible(bool(note and note.vertical))
        if self.body_stack.currentWidget() is self.vview:
            self.mode_btn.setText("編集")
            self.mode_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogContentsView))
        else:
            self.mode_btn.setText("縦表示")
            self.mode_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogListView))
        self.mode_btn.setEnabled(self.body_stack.currentWidget() in (self.vview, self.editor))

    def _cursor_index(self) -> int:
        """エディタのカーソルの位置（コードポイント）。"""
        text = self.editor.toPlainText()
        return textops.from_utf16(text, self.editor.textCursor().position())

    def _edit_at(self, index: int) -> None:
        """縦書きの表示から、横書きのエディタに移って直す。index はコードポイント（-1 ならカーソルのまま）。"""
        if self.current is None or self.body_stack.currentWidget() is not self.vview:
            return
        self._editing = True
        self._show_body()
        if index >= 0:
            text = self.editor.toPlainText()
            c = self.editor.textCursor()
            c.setPosition(textops.to_utf16(text, [min(index, len(text))])[0])
            self.editor.setTextCursor(c)
            self.editor.centerCursor()
        self.editor.setFocus()

    def toggle_vertical_edit(self) -> None:
        if self.current is None or not self.current.vertical:
            return
        w = self.body_stack.currentWidget()
        if w is self.vview:
            self._edit_at(-1)
        elif w is self.editor:
            self._editing = False
            self._show_body()
            self.vview.setFocus()

    def _ensure_editing(self) -> None:
        if self.body_stack.currentWidget() is self.vview:
            self._edit_at(-1)

    def _on_editor(self, fn):
        """エディタを操作するメニュー。縦書きの表示中なら、先にエディタへ移る。"""
        def run():
            self._ensure_editing()
            fn()
        return run

    def reveal(self) -> None:
        if self.current and self.current.secret:
            self._revealed = True
            self._show_body()
            self._focus_body()

    def _open_link(self, url: str) -> None:
        """既定のブラウザで開く。http / https だけ（ほかの形は、別のアプリの起動になりうる）。"""
        q = QUrl(url)
        if q.scheme() not in ("http", "https") or not QDesktopServices.openUrl(q):
            self.status.showMessage("リンクを開けませんでした", 5000)

    def _changed(self, list_too: bool = True) -> None:
        self.vault.touch(self.current)
        if list_too:
            self._refresh_note(self.current)
        self.schedule_save()

    def _on_title(self, text: str) -> None:
        if self._loading or not self.current:
            return
        self.current.title = text
        self._changed()

    def _on_body(self) -> None:
        if self._loading or not self.current or self.current.deleted:
            return
        self.current.body = self.editor.toPlainText()
        self._changed(list_too=not self.current.title.strip())

    def _on_category_combo(self, _i: int) -> None:
        if not self._loading and self.current:
            self._set_category(self.cat_combo.currentText())

    def _set_category(self, cat: str) -> None:
        if not self.current or self.current.category == cat:
            return
        self.current.category = cat
        self._changed()
        self._rebuild_tabs()
        self._sync_meta_from_note()

    def _on_project(self, text: str) -> None:
        if self._loading or not self.current:
            return
        self.current.project = text.strip()
        self._changed()

    def _on_date(self, d: QDate) -> None:
        if self._loading or not self.current:
            return
        self.current.date = d.toString("yyyy-MM-dd")
        self._changed()
        self._rebuild_note_tabs()  # 日付の順に並んでいる
        self._rebuild_side_lists()

    def _on_secret(self, on: bool) -> None:
        if self._loading or not self.current:
            return
        self.current.secret = on
        self._revealed = True  # 自分で付けた直後は伏せない
        self._changed()
        self.refilter()  # 一覧の本文の伏せ字を直す

    def _on_pin(self, on: bool) -> None:
        if self._loading or not self.current:
            return
        self.current.pinned = on
        self._changed()
        self.refilter()

    def _on_vertical(self, on: bool) -> None:
        if self._loading or not self.current:
            return
        self.current.vertical = on
        self._editing = False
        self._changed(list_too=False)
        self._show_body()
        self._focus_body()

    def show_history(self) -> None:
        note = self.current
        if note is None or not self.vault:
            return
        self.save_now()  # いまの中身を保存してから比べる
        if self.vault is None:
            return
        revealed = self._revealed or not note.secret
        dlg = HistoryDialog(note, self.editor.font_px(), revealed, self)
        if not note.history:
            self.status.showMessage("このメモにはまだ前の版がありません（書き換えると残ります）", 5000)
        if dlg.exec() and dlg.chosen is not None:
            self.vault.restore_version(note, dlg.chosen)
            self._load_note(note)
            if revealed:
                self.reveal()
            self._refresh_note(note)
            self.save_now()
            self.status.showMessage("前の版に戻しました。戻す前の中身は履歴に残っています", 6000)

    def trash_current(self) -> None:
        if not self.current or self.current.deleted:
            return
        self.vault.trash(self.current)
        self.schedule_save()
        self._next_after_remove()

    def restore_current(self) -> None:
        if not self.current or not self.current.deleted:
            return
        self.vault.restore(self.current)
        self.schedule_save()
        self._rebuild_category_combo()
        self._next_after_remove()

    def purge_current(self) -> None:
        if not self.current or not self.current.deleted:
            return
        if QMessageBox.question(self, "完全に削除", f"「{self.current.display_title}」を完全に削除します。元に戻せません。"
                                ) != QMessageBox.StandardButton.Yes:
            return
        self.vault.purge(self.current)
        self.save_now()
        self._next_after_remove()

    def empty_trash(self) -> None:
        if not self.vault or not self.vault.trashed_notes():
            return
        n = len(self.vault.trashed_notes())
        if QMessageBox.question(self, "ゴミ箱を空にする", f"ゴミ箱の {n} 件を完全に削除します。元に戻せません。"
                                ) != QMessageBox.StandardButton.Yes:
            return
        self.vault.empty_trash()
        self.save_now()
        self._next_after_remove()

    def _next_after_remove(self) -> None:
        row = self.table.currentIndex().row()
        self._load_note(None)
        self._drop_docs(keep={n.id for n in self.vault.notes})  # 完全に削除したメモの文書を捨てる
        self._rebuild_tabs()
        self._rebuild_side_lists()
        self.refilter()
        if self.model.hits:
            row = min(max(row, 0), len(self.model.hits) - 1)
            self.table.selectRow(row)
            self._load_note(self.model.hits[row].note)
        self.set_list_visible(True)  # 消したあとは次を選べるように一覧を出す

    # ================================================================ エディタまわり

    def _open_find(self, replace: bool) -> None:
        if self.current is None:
            return
        self.reveal()
        self._ensure_editing()
        self.findbar.open_bar(replace)

    def go_to_line(self) -> None:
        if self.current is None:
            return
        n, ok = QInputDialog.getInt(self, "行へ移動", f"行番号（1〜{self.editor.blockCount()}）",
                                    self.editor.textCursor().blockNumber() + 1, 1, self.editor.blockCount())
        if ok:
            self.reveal()
            self._ensure_editing()
            self.editor.go_to_line(n)

    def toggle_wrap(self, on: bool) -> None:
        self.editor.setLineWrapMode(TextEditor.LineWrapMode.WidgetWidth if on else TextEditor.LineWrapMode.NoWrap)
        self.config["word_wrap"] = on
        self.config.save()

    def _on_zoom(self, px: int) -> None:
        self.config["font_px"] = px
        self.vview.set_font_px(px)
        self.status.showMessage(f"文字の大きさ {px}px", 1500)

    def toggle_whitespace(self, on: bool) -> None:
        self.editor.set_show_whitespace(on)
        self.config["show_whitespace"] = on
        self.config.save()

    def toggle_rotate_latin(self, on: bool) -> None:
        self.vview.set_upright(not on)
        self.config["vertical_rotate_latin"] = on
        self.config.save()

    def toggle_ruler(self, on: bool) -> None:
        self.editor.set_ruler(on)
        self.config["ruler"] = on
        self.config.save()

    def set_ruler_columns(self) -> None:
        n, ok = QInputDialog.getInt(
            self, "縦線の位置", "何文字目に縦線を引くか（半角で数え、全角は 2 文字分。0 で引かない）",
            self.config["ruler_columns"], 0, 1000)
        if not ok:
            return
        self.config["ruler_columns"] = n
        self.config.save()
        self.editor.set_ruler(self.ruler_act.isChecked(), n)

    def _update_pos(self) -> None:
        if self.current is None:
            self.pos_label.setText("")
            return
        c = self.editor.textCursor()
        text_len = len(self.editor.toPlainText())
        sel = len(c.selectedText())
        width = self.editor.cursor_display_column() + 1
        self.pos_label.setText(f"{c.blockNumber() + 1} 行 {c.positionInBlock() + 1} 文字目（幅 {width}）／ {text_len} 文字"
                               + (f"（選択 {sel}）" if sel else ""))

    def _update_term_highlight(self, jump: bool = False) -> None:
        """一覧の検索語を、開いているメモの本文で薄く色付けする。"""
        if self.current is None:
            self.editor.set_term_spans([])
            self.vview.set_spans([])
            return
        q = search.parse_query(self.search_edit.text())
        terms = q.positive_terms
        if not terms or "body" not in self.current_filter().search_in:
            self.editor.set_term_spans([])
            self.vview.set_spans([])
            return
        text = self.editor.toPlainText()
        norm = search.normalize(text)
        spans = []
        if len(norm) == len(text):
            for t in terms:
                start = norm.find(t)
                while start >= 0 and len(spans) < 2000:
                    spans.append((start, start + len(t)))
                    start = norm.find(t, start + len(t))
        spans.sort()
        flat = [p for s in spans for p in s]
        conv = textops.to_utf16(text, flat)
        self.editor.set_term_spans(list(zip(conv[0::2], conv[1::2])))
        self.vview.set_spans(spans)
        if jump and spans and self.body_stack.currentWidget() is self.vview:
            self.vview.scroll_to_index(spans[0][0])
        if jump and spans and not (self.current.secret and not self._revealed):
            self.editor.select_span(text, *spans[0])
            c = self.editor.textCursor()
            c.clearSelection()
            self.editor.setTextCursor(c)
            self.editor.centerCursor()
