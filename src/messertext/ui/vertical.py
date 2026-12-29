"""縦書きの表示（読むだけ）。Qt には縦書きの組版が無い（QTBUG-529）ので、1 文字ずつ並べて描く。

- 列は右から左へ。1 行（段落）ごとに新しい列を始め、長い行は窓の高さで折り返す
- 漢字・かな・全角は正立。約物（、。「」ー… など）はフォントの縦書き用の字形（OpenType の vert）で出す
- 半角の英数字は 1 字ずつ立てる（括弧・ハイフンなどは寝かせる）。設定で、続きをまとめて 90 度寝かせる形にもできる。
  半角数字だけの 1〜2 桁は 1 マスに横に並べる（縦中横）
- 、。が列の頭に来るときは、前の列の下にぶら下げる
"""

from __future__ import annotations

import math
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QAbstractScrollArea, QMenu, QToolTip

from ..textops import find_urls
from .editor import FIND_BG, LINK_FG, LINK_TIP, add_link_actions, monospace_font

LINE_PITCH = 1.75  # 列の間隔（文字の大きさの倍）
HANG = set("、。，．､｡")  # 列の頭に来たら前の列にぶら下げる
SMALL_KANA = set("ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶㇰㇱㇲㇳㇴㇵㇶㇷㇸㇹㇺㇻㇼㇽㇾㇿ")
TAB_CELLS = 2
ROTATE_ALWAYS = set("()[]{}<>-_~")  # 半角を立てるときも、これだけは寝かせる（立てると縦の流れに合わない）
HALF_CELL = set(".,:;'\"`")  # 立てるとき半マスにして真ん中に描く（0.5 の . が左下に離れて見えた）


def _rotated(ch: str) -> bool:
    """寝かせて描く字か（半角の英数字・記号）。"""
    if ch in "\t　":
        return False
    return unicodedata.east_asian_width(ch) in ("Na", "N")


@dataclass
class Cell:
    """縦に並べた 1 マス分（寝かせた語は数マス分）。i, j は本文の中の位置（コードポイント）。"""
    col: int
    row: float
    rows: float  # 縦に何マス分か
    text: str
    kind: str  # "up"（正立）・"rot"（寝かせる）・"tcy"（縦中横）・"blank"
    i: int
    j: int


def layout(text: str, rows_per_col: int, em: float, half_width, upright: bool = True) -> tuple[list[Cell], int]:
    """本文を列とマスに並べる。half_width(s) は寝かせる文字列の長さ（px）。戻り値は (マス, 列の数)。
    upright なら半角の英数字を 1 字ずつ立てる（github・20261102 を立てたい、2026-11-02）。偽なら続きを寝かせる。"""
    rows_per_col = max(2, rows_per_col)
    cells: list[Cell] = []
    col = 0
    pos = 0
    for line in text.split("\n"):
        row = 0.0
        k = 0
        n = len(line)
        while k < n:
            ch = line[k]
            if _rotated(ch):
                m = k
                while m < n and _rotated(line[m]):
                    m += 1
                run = line[k:m]
                if run.isascii() and run.isdigit() and len(run) <= 2:
                    if row + 1 > rows_per_col:
                        col, row = col + 1, 0.0
                    cells.append(Cell(col, row, 1, run, "tcy", pos + k, pos + m))
                    row += 1
                elif upright:  # 1 字ずつ立てる。括弧・ハイフンなどだけは寝かせる
                    for a in range(k, m):
                        c = line[a]
                        if c == " ":
                            kind, h = "blank", 0.5
                        elif c in ROTATE_ALWAYS:
                            kind, h = "rot", half_width(c) / em
                        elif c in HALF_CELL:
                            kind, h = "uph", 0.5
                        else:
                            kind, h = "uph", 1.0
                        if row + h > rows_per_col + 1e-6:
                            col, row = col + 1, 0.0
                        cells.append(Cell(col, row, h, c, kind, pos + a, pos + a + 1))
                        row += h
                else:
                    a = k
                    while a < m:  # 列に入る分ずつ
                        room = rows_per_col - row
                        b = a
                        while b < m and half_width(line[a:b + 1]) / em <= room + 1e-6:
                            b += 1
                        if b == a:
                            if row > 0:
                                col, row = col + 1, 0.0
                                continue
                            b = a + 1  # 1 文字でも入らない（ありえないが止まらないように）
                        h = half_width(line[a:b]) / em
                        cells.append(Cell(col, row, h, line[a:b], "rot", pos + a, pos + b))
                        row += h
                        a = b
                        if a < m and row >= rows_per_col - 1e-6:
                            col, row = col + 1, 0.0
                k = m
                continue
            size = TAB_CELLS if ch == "\t" else 1
            if row + size > rows_per_col + 1e-6:
                if ch in HANG and row <= rows_per_col + 1e-6:
                    cells.append(Cell(col, row, 1, ch, "up", pos + k, pos + k + 1))  # ぶら下げ
                    k += 1
                    row = rows_per_col + 1.0  # 次の字で列を替える（行がここで終われば余計な列を作らない）
                    continue
                col, row = col + 1, 0.0
            kind = "blank" if ch in "\t　" else "up"
            cells.append(Cell(col, row, size, ch, kind, pos + k, pos + k + 1))
            row += size
            k += 1
        col += 1
        pos += n + 1
    return cells, max(col, 1)


class VerticalView(QAbstractScrollArea):
    """縦書きで読むための表示。ダブルクリック・Enter で、その位置から横書きのエディタで直す。"""

    editRequested = Signal(int)  # 編集を始める位置（コードポイント。-1 ならエディタのカーソルのまま）
    zoomRequested = Signal(int)  # +1 で大きく、-1 で小さく
    linkActivated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("vertical")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.viewport().setAutoFillBackground(True)
        pal = self.viewport().palette()
        pal.setColor(self.viewport().backgroundRole(), QColor("white"))
        self.viewport().setPalette(pal)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.setToolTip("縦書きの表示です。ダブルクリック・Enter でその位置から編集します")
        self._text = ""
        self._spans: list[tuple[int, int]] = []
        self._links: list[tuple[int, int]] = []  # URL の範囲（コードポイント）
        self._pressed_link: tuple[int, int] | None = None
        self.viewport().setMouseTracking(True)
        self._cells: list[Cell] = []
        self._cols = 1
        self._upright = True
        self.set_font_px(16)

    # ---- 中身 -----------------------------------------------------------------

    def set_font_px(self, px: int) -> None:
        self._font = monospace_font(px)
        self._vfont = QFont(self._font)
        self._vfont.setFeature(QFont.Tag("vert"), 1)  # 縦書き用の約物（、。「」ー… ）
        self._fm = QFontMetricsF(self._font)
        self._em = float(self._font.pixelSize())
        self._relayout()

    def font_px(self) -> int:
        return self._font.pixelSize()

    def set_upright(self, on: bool) -> None:
        """半角の英数字を 1 字ずつ立てるか（偽なら寝かせる）。"""
        if on != self._upright:
            self._upright = on
            self._relayout()

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self._links = find_urls(text)
            self._relayout()

    def text(self) -> str:
        return self._text

    def set_spans(self, spans: list[tuple[int, int]]) -> None:
        """色付けする範囲（コードポイント）。一覧の検索語。"""
        self._spans = list(spans)
        self.viewport().update()

    def clear(self) -> None:
        self._text = ""
        self._spans = []
        self._links = []
        self._pressed_link = None
        self._relayout()

    # ---- 並べ方 ---------------------------------------------------------------

    def _margin(self) -> float:
        return self._em

    def _pitch(self) -> float:
        return self._em * LINE_PITCH

    def rows_per_col(self) -> int:
        return max(2, int((self.viewport().height() - 2 * self._margin()) // self._em))

    def _relayout(self) -> None:
        """並べ直す（10 万字で約 0.5 秒。高さ・中身・大きさが変わったときだけ）。"""
        self._rows = self.rows_per_col()
        self._cells, self._cols = layout(self._text, self._rows, self._em, self._fm.horizontalAdvance,
                                         self._upright)
        self._col_start = [0] * (self._cols + 1)  # 列ごとの最初のマスの番号（マスは列の順に並んでいる）
        k = 0
        for col in range(self._cols + 1):
            while k < len(self._cells) and self._cells[k].col < col:
                k += 1
            self._col_start[col] = k
        self._update_range()

    def _update_range(self) -> None:
        old_max = self.horizontalScrollBar().maximum()
        old_val = self.horizontalScrollBar().value()
        content = self._cols * self._pitch() + 2 * self._margin()
        bar = self.horizontalScrollBar()
        bar.setRange(0, max(0, int(math.ceil(content - self.viewport().width()))))
        bar.setPageStep(self.viewport().width())
        bar.setSingleStep(int(self._pitch()))
        bar.setValue(bar.maximum() - (old_max - old_val))  # 右端（書き出し）からの位置を保つ
        self.viewport().update()

    def _content_width(self) -> float:
        return max(self.viewport().width(), self._cols * self._pitch() + 2 * self._margin())

    def _origin_x(self) -> float:
        """内容の左端が、いま画面のどこにあるか。"""
        return -self.horizontalScrollBar().value()

    def _col_center(self, col: int) -> float:
        return self._origin_x() + self._content_width() - self._margin() - (col + 0.5) * self._pitch()

    def cell_rect(self, c: Cell) -> QRectF:
        x = self._col_center(c.col) - self._em / 2
        return QRectF(x, self._margin() + c.row * self._em, self._em, c.rows * self._em)

    def _col_at(self, x: float) -> float:
        return (self._origin_x() + self._content_width() - self._margin() - x) / self._pitch() - 0.5

    def _cells_between(self, x0: float, x1: float) -> list[Cell]:
        """画面の x0〜x1 にかかる列のマス。"""
        lo = max(0, int(math.floor(self._col_at(x1))) - 1)
        hi = min(self._cols - 1, int(math.ceil(self._col_at(x0))) + 1)
        if hi < lo:
            return []
        return self._cells[self._col_start[lo]:self._col_start[hi + 1]]

    def cells(self) -> list[Cell]:
        return self._cells

    def column_count(self) -> int:
        return self._cols

    # ---- 描く -----------------------------------------------------------------

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.rows_per_col() != self._rows:
            self._relayout()
        else:
            self._update_range()  # 幅だけ変わったなら並べ直さない

    def paintEvent(self, _e) -> None:
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        vw = self.viewport().width()
        asc, desc = self._fm.ascent(), self._fm.descent()
        for c in self._cells_between(0, vw):
            r = self.cell_rect(c)
            self._paint_spans(p, c, r)
            if c.kind == "blank":
                continue
            if self._link_of(c.i, c.j):  # 字を青くし、右に線を引く（縦書きの下線にあたる）
                p.setPen(LINK_FG)
                p.drawLine(QPointF(r.right() + 1, r.top()), QPointF(r.right() + 1, r.bottom()))
            else:
                p.setPen(QColor("#1e1e1e"))
            if c.kind == "up":
                p.setFont(self._vfont)
                x, base = r.left(), r.top() + self._em / 2 + (asc - desc) / 2
                if c.text in SMALL_KANA:  # 小書きのかなは右上へ（このフォントの vert では寄らない）
                    x, base = x + self._em * 0.1, base - self._em * 0.1
                p.drawText(QPointF(x, base), c.text)
            elif c.kind == "uph":  # 立てた半角は列の真ん中に
                p.setFont(self._font)
                if c.text in HALF_CELL:  # 字の形そのものをマスの真ん中に
                    t = self._fm.tightBoundingRect(c.text)
                    p.drawText(QPointF(r.center().x() - t.center().x(), r.center().y() - t.center().y()), c.text)
                else:
                    w = self._fm.horizontalAdvance(c.text)
                    p.drawText(QPointF(r.center().x() - w / 2, r.top() + self._em / 2 + (asc - desc) / 2), c.text)
            elif c.kind == "tcy":
                p.setFont(self._font)
                w = self._fm.horizontalAdvance(c.text)
                if w > self._em:  # 2 桁が 1 マスに入らないときは横を詰める
                    p.save()
                    p.translate(r.center().x(), 0)
                    p.scale(self._em / w, 1)
                    p.drawText(QPointF(-w / 2, r.top() + self._em / 2 + (asc - desc) / 2), c.text)
                    p.restore()
                else:
                    p.drawText(QPointF(r.center().x() - w / 2, r.top() + self._em / 2 + (asc - desc) / 2), c.text)
            else:  # rot: 時計回りに 90 度。字の頭が右を向く
                p.setFont(self._font)
                p.save()
                p.translate(r.center().x() - (asc - desc) / 2, r.top())
                p.rotate(90)
                p.drawText(QPointF(0, 0), c.text)
                p.restore()
        p.end()

    def _paint_spans(self, p: QPainter, c: Cell, r: QRectF) -> None:
        for a, b in self._spans:
            if b <= c.i or a >= c.j:
                continue
            if c.kind == "rot":
                lo = self._fm.horizontalAdvance(c.text[:max(a, c.i) - c.i])
                hi = self._fm.horizontalAdvance(c.text[:min(b, c.j) - c.i])
                p.fillRect(QRectF(r.left(), r.top() + lo, r.width(), hi - lo), FIND_BG)
            else:
                p.fillRect(r, FIND_BG)

    # ---- 位置 -----------------------------------------------------------------

    def index_at(self, pt: QPointF) -> int:
        """画面の点に近い文字の位置（コードポイント）。マスの下半分なら、その字の後ろ。"""
        if not self._cells:
            return 0
        best, best_d = None, None
        near = self._cells_between(pt.x() - self._pitch(), pt.x() + self._pitch()) or self._cells
        for c in near:
            r = self.cell_rect(c)
            dx = 0 if r.left() <= pt.x() <= r.right() else min(abs(pt.x() - r.left()), abs(pt.x() - r.right()))
            dy = 0 if r.top() <= pt.y() <= r.bottom() else min(abs(pt.y() - r.top()), abs(pt.y() - r.bottom()))
            d = (dx * 4 + dy, 0)
            if best_d is None or d < best_d:
                best, best_d = c, d
        r = self.cell_rect(best)
        if best.kind == "rot":
            off = pt.y() - r.top()
            for k in range(len(best.text) + 1):
                if self._fm.horizontalAdvance(best.text[:k]) >= off:
                    if k > 0:
                        prev = self._fm.horizontalAdvance(best.text[:k - 1])
                        if off - prev < self._fm.horizontalAdvance(best.text[:k]) - off:
                            return best.i + k - 1
                    return best.i + k
            return best.j
        if pt.y() > r.center().y() and pt.y() <= r.bottom() + self._em:
            return best.j
        return best.i

    def scroll_to_index(self, index: int) -> None:
        """その位置の列が見えるようにする。"""
        for c in self._cells:
            if c.i <= index < c.j or (index == c.j and c is self._cells[-1]):
                r = self.cell_rect(c)
                bar = self.horizontalScrollBar()
                vw = self.viewport().width()
                if r.left() < 0:
                    bar.setValue(int(bar.value() + r.left() - self._pitch()))
                elif r.right() > vw:
                    bar.setValue(int(bar.value() + r.right() - vw + self._pitch()))
                return

    def scroll_to_start(self) -> None:
        bar = self.horizontalScrollBar()
        bar.setValue(bar.maximum())

    # ---- リンク ---------------------------------------------------------------

    def _link_of(self, i: int, j: int) -> tuple[int, int] | None:
        """本文の i〜j にかかるリンク。"""
        k = bisect_right(self._links, (j - 1, len(self._text))) - 1
        return self._links[k] if k >= 0 and self._links[k][1] > i else None

    def link_at(self, pt: QPointF) -> tuple[int, int] | None:
        """画面の点の字がリンクなら、その範囲。字の上でなければ None。"""
        for c in self._cells_between(pt.x(), pt.x()):
            r = self.cell_rect(c)
            if r.contains(pt):
                if c.kind != "rot" or len(c.text) == 1:
                    return self._link_of(c.i, c.j)
                for k in range(len(c.text)):  # 寝かせた続きは、URL でない字も同じマスに入る
                    if r.top() + self._fm.horizontalAdvance(c.text[:k + 1]) >= pt.y():
                        return self._link_of(c.i + k, c.i + k + 1)
        return None

    def viewportEvent(self, e) -> bool:
        if e.type() == QEvent.Type.ToolTip and self.link_at(QPointF(e.pos())):
            QToolTip.showText(e.globalPos(), LINK_TIP, self.viewport())
            return True
        return super().viewportEvent(e)

    def mouseMoveEvent(self, e) -> None:
        on = e.modifiers() & Qt.KeyboardModifier.ControlModifier and self.link_at(e.position())
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.IBeamCursor)

    def mousePressEvent(self, e) -> None:
        self._pressed_link = None
        if e.button() == Qt.MouseButton.LeftButton and e.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self._pressed_link = self.link_at(e.position())
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        link, self._pressed_link = self._pressed_link, None
        if link and self.link_at(e.position()) == link:
            self.linkActivated.emit(self._text[link[0]:link[1]])
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e) -> None:
        link = self.link_at(QPointF(e.pos()))
        if link:
            menu = QMenu(self)
            add_link_actions(menu, self._text[link[0]:link[1]], self.linkActivated.emit)
            menu.exec(e.globalPos())
            menu.deleteLater()

    # ---- 操作 -----------------------------------------------------------------

    def mouseDoubleClickEvent(self, e) -> None:
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return  # Ctrl+クリックの続き（リンク）で編集に移らない
        if e.button() == Qt.MouseButton.LeftButton:
            self.editRequested.emit(self.index_at(e.position()))
        else:
            super().mouseDoubleClickEvent(e)

    def wheelEvent(self, e) -> None:
        dy = e.angleDelta().y() or e.angleDelta().x()
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if dy:
                self.zoomRequested.emit(1 if dy > 0 else -1)
            return
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() + int(dy * self._pitch() / 40))  # 下へ回すと先（左）へ進む

    def keyPressEvent(self, e) -> None:
        bar = self.horizontalScrollBar()
        key = e.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.editRequested.emit(-1)
        elif key == Qt.Key.Key_Left:
            bar.setValue(bar.value() - bar.singleStep())
        elif key == Qt.Key.Key_Right:
            bar.setValue(bar.value() + bar.singleStep())
        elif key in (Qt.Key.Key_PageDown, Qt.Key.Key_Space, Qt.Key.Key_Down):
            bar.setValue(bar.value() - bar.pageStep() + int(self._pitch()))
        elif key in (Qt.Key.Key_PageUp, Qt.Key.Key_Up):
            bar.setValue(bar.value() + bar.pageStep() - int(self._pitch()))
        elif key == Qt.Key.Key_Home:
            bar.setValue(bar.maximum())
        elif key == Qt.Key.Key_End:
            bar.setValue(0)
        else:
            super().keyPressEvent(e)
