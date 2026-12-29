"""本文のエディタ（行番号・現在行の強調・一致の強調・行の操作）と、検索／置換バー。"""

from __future__ import annotations

import re
from datetime import datetime

from PySide6.QtCore import QEvent, QMimeData, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
    QShortcut,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QPlainTextDocumentLayout,
    QCheckBox,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .. import textops
from ..textops import FindOptions

FIND_BG = QColor("#ffd54f")
FIND_CURRENT_BG = QColor("#ff9800")
TERM_BG = QColor("#c8f0c8")
CURRENT_LINE_BG = QColor("#f2f6fd")
LINK_FG = QColor("#1a56c4")
LINK_HOVER_BG = QColor("#d4e2fa")
LINK_LIMIT = 1000  # 色を付けるリンクの数
LINK_TIP = "Ctrl+クリックで開く"


def add_link_actions(menu, url: str, open_link) -> None:
    """右クリックのメニューの先頭に、リンクの操作を足す。"""
    first = menu.actions()[0] if menu.actions() else None
    for text, slot in (("リンクを開く", lambda: open_link(url)),
                       ("リンクをコピー", lambda: QApplication.clipboard().setText(url))):
        a = QAction(text, menu)
        a.triggered.connect(slot)
        menu.insertAction(first, a)
    if first:
        menu.insertSeparator(first)


class _LineNumberArea(QWidget):
    def __init__(self, editor: "TextEditor"):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event) -> None:
        self.editor.paint_line_numbers(event)


class _Ruler(QWidget):
    """エディタの上の目盛り。1 桁＝半角 1 文字の幅（全角は 2 桁）。"""

    def __init__(self, editor: "TextEditor"):
        super().__init__(editor)
        self.editor = editor
        f = QFont(self.font())
        f.setPixelSize(10)
        self.setFont(f)

    def paintEvent(self, event) -> None:
        ed = self.editor
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#eef0f3"))
        lnw = ed.line_number_width()
        h = self.height()
        cw = ed.column_width()
        p.setClipRect(lnw, 0, self.width() - lnw, h)
        cur = ed.cursor_display_column()
        first = max(0, int(-ed.column_x(0) // cw) - 1)
        last = first + int(self.width() // cw) + 2
        # カーソルのある桁（全角の上なら 2 桁分）
        cur_w = ed.cursor_char_columns()
        x = lnw + ed.column_x(cur)
        p.fillRect(int(x), 0, max(1, int(cw * cur_w)), h, QColor("#cfe0fb"))
        if ed.guide_column > 0:
            gx = lnw + ed.column_x(ed.guide_column)
            p.fillRect(int(gx) - 1, 0, 2, h, QColor("#d9534f"))
        p.setPen(QColor("#6b7280"))
        for c in range(first, last + 1):
            x = round(lnw + ed.column_x(c))
            if c % 10 == 0:
                p.drawLine(x, h - 9, x, h - 1)
                if c:
                    p.drawText(x + 2, 0, 40, h - 6, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(c))
            elif c % 5 == 0:
                p.drawLine(x, h - 6, x, h - 1)
            else:
                p.drawLine(x, h - 3, x, h - 1)
        p.setPen(QColor("#c3c8d0"))
        p.drawLine(0, h - 1, self.width(), h - 1)


class PlainTextView(QPlainTextEdit):
    """コピーで素の文字だけを渡す。Qt の既定は HTML と Markdown も入れ、1 行が 1 段落になるので、
    ChatGPT などに貼ると改行が 2 行になった（2026-12-29）。"""

    def createMimeDataFromSelection(self) -> QMimeData:
        data = QMimeData()
        data.setText(self.textCursor().selection().toPlainText())
        return data


class TextEditor(PlainTextView):
    zoomChanged = Signal(int)
    linkActivated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("body")  # style.py で等幅フォントを指定する
        self.guide_column = 0  # 縦線を引く桁（0 で引かない）
        self.show_whitespace = True
        self._ruler_on = False
        self._ruler = _Ruler(self)
        self._ruler.hide()
        self._numbers = _LineNumberArea(self)
        self._find_spans: list[tuple[int, int]] = []  # UTF-16 の位置
        self._term_spans: list[tuple[int, int]] = []
        self._current_find: tuple[int, int] | None = None
        self._link_cache: tuple = (None, -1, [])  # 文書, その版, [(開始, 終わり, URL)]（UTF-16）
        self._hover_link: tuple[int, int, str] | None = None
        self._pressed_link: tuple[int, int, str] | None = None
        self.viewport().setMouseTracking(True)
        self.textChanged.connect(self._refresh_selections)
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_numbers)
        self.cursorPositionChanged.connect(self._refresh_selections)
        self.cursorPositionChanged.connect(self._ruler.update)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self._ruler.update())
        self._update_margin()
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        # 検索バーに入力中もエディタの選択（いまの一致）が見えるよう、非アクティブでも同じ色にする
        pal = self.palette()
        for role in (QPalette.ColorRole.Highlight, QPalette.ColorRole.HighlightedText):
            pal.setColor(QPalette.ColorGroup.Inactive, role, pal.color(QPalette.ColorGroup.Active, role))
        self.setPalette(pal)

    # ---- 行番号 -----------------------------------------------------------

    def line_number_width(self) -> int:
        digits = max(3, len(str(self.blockCount())))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _ruler_height(self) -> int:
        return 18 if self._ruler_on else 0

    def _update_margin(self, *_):
        self.setViewportMargins(self.line_number_width(), self._ruler_height(), 0, 0)
        self._place_margins()

    def _place_margins(self) -> None:
        cr = self.contentsRect()
        top = self._ruler_height()
        self._numbers.setGeometry(QRect(cr.left(), cr.top() + top, self.line_number_width(), cr.height() - top))
        self._ruler.setGeometry(QRect(cr.left(), cr.top(), cr.width(), top))
        self._ruler.setVisible(self._ruler_on)
        self._ruler.update()

    # ---- 目盛り・縦線 -----------------------------------------------------

    def set_ruler(self, on: bool, guide_column: int | None = None) -> None:
        self._ruler_on = on
        if guide_column is not None:
            self.guide_column = max(0, guide_column)
        self._update_margin()
        self.viewport().update()

    def column_width(self) -> float:
        """半角 1 文字の幅。文字の大きさを偶数ピクセルにしているので、全角はちょうど 2 倍。"""
        return QFontMetricsF(self.font()).horizontalAdvance("0")

    def column_x(self, column: int) -> float:
        """column 桁目の左端の x（viewport の座標）。"""
        return self.document().documentMargin() + self.contentOffset().x() + column * self.column_width()

    def cursor_display_column(self) -> int:
        """カーソルの前にある文字の表示幅（全角 2・タブは字下げの位置まで）。"""
        x = self.cursorRect().left() - self.column_x(0)
        return max(0, round(x / self.column_width()))

    def cursor_char_columns(self) -> int:
        c = self.textCursor()
        text = c.block().text()
        i = c.positionInBlock()
        if i >= len(text):
            return 1
        return max(1, round(QFontMetricsF(self.font()).horizontalAdvance(text[i]) / self.column_width()))

    # ---- 文書の差し替え（メモごとに元に戻すの履歴を持たせる） --------------

    def make_document(self, text: str) -> QTextDocument:
        doc = QTextDocument(self)
        doc.setDocumentLayout(QPlainTextDocumentLayout(doc))
        doc.setDefaultFont(self.font())
        doc.setPlainText(text)  # 元に戻すの履歴は空から始まる
        return doc

    def show_document(self, doc: QTextDocument) -> None:
        """文書を差し替える。フォント・タブ幅・折り返しは文書側の設定なので、付け直す。"""
        wrap = self.lineWrapMode()
        self._hover_link = self._pressed_link = None
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.setDocument(doc)
        doc.setDefaultFont(self.font())
        self.setTabStopDistance(self.column_width() * 4)
        self.setLineWrapMode(wrap)
        self._update_margin()
        self._refresh_selections()

    # ---- 空白の印 ---------------------------------------------------------

    def set_show_whitespace(self, on: bool) -> None:
        self.show_whitespace = on
        self.viewport().update()

    def _char_rect(self, block, pos16: int):
        c = QTextCursor(block)
        c.setPosition(block.position() + pos16)
        return self.cursorRect(c)

    def _paint_whitespace(self, p: QPainter) -> None:
        """全角スペースは点線の四角、タブは矢印、行末の空白は薄い赤。値をコピーしたときに混じる空白に気づけるように。"""
        block = self.firstVisibleBlock()
        bottom = self.viewport().height()
        box_pen = QPen(QColor("#5f86d0"))
        box_pen.setStyle(Qt.PenStyle.DotLine)
        tab_pen = QPen(QColor("#a8aeb8"))
        trail = QColor(229, 57, 53, 45)
        while block.isValid():
            top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
            if top > bottom:
                break
            text = block.text()
            marks = textops.whitespace_marks(text) if block.isVisible() else []
            if marks:
                starts = textops.to_utf16(text, [i for i, _, _ in marks])
                for (i, kind, trailing), s16 in zip(marks, starts):
                    r1 = self._char_rect(block, s16)
                    r2 = self._char_rect(block, s16 + 1)  # 空白は UTF-16 で 1 単位
                    x2 = r2.left() if r2.top() == r1.top() else r1.left() + self.column_width()
                    rect = QRectF(r1.left(), r1.top(), max(2.0, x2 - r1.left()), r1.height())
                    if trailing:
                        p.fillRect(rect, trail)
                    if kind == "zenkaku":
                        p.setPen(box_pen)
                        p.drawRect(rect.adjusted(1.5, 2.5, -1.5, -2.5))
                    elif kind == "tab":
                        p.setPen(tab_pen)
                        y = rect.center().y()
                        x1, x2 = rect.left() + 2, min(rect.right() - 2, rect.left() + 2 + self.column_width() * 2)
                        p.drawLine(QPointF(x1, y), QPointF(x2, y))
                        p.drawLine(QPointF(x2 - 3, y - 3), QPointF(x2, y))
                        p.drawLine(QPointF(x2 - 3, y + 3), QPointF(x2, y))
            block = block.next()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self.viewport())
        if self.show_whitespace:
            self._paint_whitespace(p)
        if self.guide_column > 0:
            pen = QPen(QColor("#e8a6a3"))
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            x = round(self.column_x(self.guide_column))
            p.drawLine(x, 0, x, self.viewport().height())

    def _update_numbers(self, rect, dy):
        if dy:
            self._numbers.scroll(0, dy)
        else:
            self._numbers.update(0, rect.y(), self._numbers.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_margins()

    def paint_line_numbers(self, event) -> None:
        p = QPainter(self._numbers)
        p.fillRect(event.rect(), QColor("#eef0f3"))
        block = self.firstVisibleBlock()
        num = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        current = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                p.setPen(QColor("#1d2330") if num == current else QColor("#9aa1ab"))
                p.drawText(0, top, self._numbers.width() - 6, self.fontMetrics().height(),
                           Qt.AlignmentFlag.AlignRight, str(num + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            num += 1

    # ---- 強調 -------------------------------------------------------------

    def set_find_spans(self, spans16: list[tuple[int, int]], current: tuple[int, int] | None):
        self._find_spans = spans16
        self._current_find = current
        self._refresh_selections()

    def set_term_spans(self, spans16: list[tuple[int, int]]):
        self._term_spans = spans16
        self._refresh_selections()

    def _span_selection(self, start: int, end: int, color: QColor) -> QTextEdit.ExtraSelection:
        sel = QTextEdit.ExtraSelection()
        cur = QTextCursor(self.document())
        cur.setPosition(start)
        cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        sel.cursor = cur
        sel.format.setBackground(color)
        return sel

    def _refresh_selections(self):
        sels = []
        line = QTextEdit.ExtraSelection()
        line.format.setBackground(CURRENT_LINE_BG)
        line.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        cur = self.textCursor()
        cur.clearSelection()
        line.cursor = cur
        sels.append(line)
        for link in self.links()[:LINK_LIMIT]:
            sel = self._span_selection(link[0], link[1], LINK_HOVER_BG)
            if link != self._hover_link:
                sel.format.clearBackground()
            sel.format.setForeground(LINK_FG)
            sel.format.setFontUnderline(True)
            sels.append(sel)
        # 数が多いときは見えている範囲の近くだけで十分だが、まずは上限で抑える
        for s, e in self._term_spans[:2000]:
            sels.append(self._span_selection(s, e, TERM_BG))
        for s, e in self._find_spans[:5000]:
            sels.append(self._span_selection(s, e, FIND_BG))
        if self._current_find:
            sels.append(self._span_selection(*self._current_find, FIND_CURRENT_BG))
        self.setExtraSelections(sels)

    # ---- リンク -----------------------------------------------------------

    def links(self) -> list[tuple[int, int, str]]:
        """本文の URL（UTF-16 の位置）。文書が変わったときだけ探し直す。"""
        doc = self.document()
        if self._link_cache[0] is not doc or self._link_cache[1] != doc.revision():
            text = self.toPlainText()
            spans = textops.find_urls(text)
            conv = textops.to_utf16(text, [p for s in spans for p in s])
            found = [(a, b, text[s:e]) for a, b, (s, e) in zip(conv[0::2], conv[1::2], spans)]
            self._link_cache = (doc, doc.revision(), found)
        return self._link_cache[2]

    def link_at(self, pos) -> tuple[int, int, str] | None:
        """viewport の点にあるリンク。行の右の余白など、字の上でない所は None。"""
        near = self.cursorForPosition(pos).position()
        for link in self.links():
            for i in (near - 1, near):
                if link[0] <= i < link[1]:
                    c = QTextCursor(self.document())
                    c.setPosition(i)
                    r = self.cursorRect(c)
                    if QRectF(r.left(), r.top(), self.column_width(), r.height()).contains(QPointF(pos)):
                        return link
        return None

    def _set_hover_link(self, link, ctrl: bool) -> None:
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if link and ctrl else Qt.CursorShape.IBeamCursor)
        if link != self._hover_link:
            self._hover_link = link
            self._refresh_selections()

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            if self.link_at(event.pos()):
                QToolTip.showText(event.globalPos(), LINK_TIP, self.viewport())
            else:
                QToolTip.hideText()
            return True
        if event.type() == QEvent.Type.Leave:
            self._set_hover_link(None, False)
        return super().viewportEvent(event)

    def mouseMoveEvent(self, event):
        if self._pressed_link:
            return
        if event.buttons() == Qt.MouseButton.NoButton:
            self._set_hover_link(self.link_at(event.position().toPoint()),
                                 bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        self._pressed_link = None
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self._pressed_link = self.link_at(event.position().toPoint())
            if self._pressed_link:
                return  # カーソルは動かさない
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        link, self._pressed_link = self._pressed_link, None
        if link:
            if self.link_at(event.position().toPoint()) == link:
                self.linkActivated.emit(link[2])
            return
        super().mouseReleaseEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Control:
            self._set_hover_link(self._hover_link, False)
        super().keyReleaseEvent(event)

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        link = self.link_at(event.pos())
        if link:
            add_link_actions(menu, link[2], self.linkActivated.emit)
        menu.exec(event.globalPos())
        menu.deleteLater()

    # ---- 拡大・縮小 -------------------------------------------------------

    def font_px(self) -> int:
        return self.font().pixelSize()

    def set_font_px(self, px: int) -> None:
        """文字の大きさ（ピクセル）。偶数に揃える。奇数だと全角が半角の 2 倍にならず目盛りとずれる
        （BIZ UDゴシック 15px で半角 8・全角 15、2026-10-26 実測）。"""
        px = even_px(px)
        f = self.font()
        f.setPixelSize(px)
        self.setFont(f)
        self.setTabStopDistance(self.column_width() * 4)
        self._update_margin()
        self.viewport().update()
        self.zoomChanged.emit(px)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            step = 2 if event.angleDelta().y() > 0 else -2
            self.set_font_px(self.font_px() + step)
            return
        super().wheelEvent(event)

    # ---- 行の操作 ---------------------------------------------------------

    def _selected_block_range(self) -> tuple[int, int]:
        c = self.textCursor()
        doc = self.document()
        first = doc.findBlock(c.selectionStart()).blockNumber()
        last_block = doc.findBlock(c.selectionEnd())
        if c.hasSelection() and c.selectionEnd() == last_block.position() and last_block.blockNumber() > first:
            last_block = last_block.previous()
        return first, last_block.blockNumber()

    def _select_blocks(self, first: int, last: int) -> QTextCursor:
        doc = self.document()
        c = QTextCursor(doc.findBlockByNumber(first))
        end_block = doc.findBlockByNumber(last)
        c.setPosition(end_block.position() + end_block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        return c

    def duplicate_lines(self) -> None:
        c = self.textCursor()
        if c.hasSelection() and " " not in c.selectedText():
            text = c.selectedText()
            end = c.selectionEnd()
            c.setPosition(end)
            c.insertText(text)
            c.setPosition(end)
            c.setPosition(end + len(text), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(c)
            return
        first, last = self._selected_block_range()
        sel = self._select_blocks(first, last)
        text = sel.selectedText()
        sel.beginEditBlock()
        sel.setPosition(sel.selectionEnd())
        sel.insertText(" " + text)
        sel.endEditBlock()

    def delete_lines(self) -> None:
        first, last = self._selected_block_range()
        doc = self.document()
        c = self._select_blocks(first, last)
        c.beginEditBlock()
        if last + 1 < doc.blockCount():
            c.setPosition(doc.findBlockByNumber(last + 1).position(), QTextCursor.MoveMode.KeepAnchor)
        elif first > 0:
            prev = doc.findBlockByNumber(first - 1)
            end = c.selectionEnd()
            c.setPosition(prev.position() + prev.length() - 1)
            c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        c.removeSelectedText()
        c.endEditBlock()

    def move_lines(self, delta: int) -> None:
        first, last = self._selected_block_range()
        doc = self.document()
        if (delta < 0 and first == 0) or (delta > 0 and last >= doc.blockCount() - 1):
            return
        lines = self.toPlainText().split("\n")
        moving = lines[first : last + 1]
        del lines[first : last + 1]
        new_first = first + delta
        lines[new_first:new_first] = moving
        c = self._select_blocks(min(first, new_first), max(last, last + delta))
        c.beginEditBlock()
        c.insertText("\n".join(lines[min(first, new_first) : max(last, last + delta) + 1]))
        c.endEditBlock()
        sel = self._select_blocks(new_first, new_first + (last - first))
        self.setTextCursor(sel)

    def indent(self, outdent: bool = False) -> None:
        first, last = self._selected_block_range()
        doc = self.document()
        c = QTextCursor(doc)
        c.beginEditBlock()
        for n in range(first, last + 1):
            block = doc.findBlockByNumber(n)
            c.setPosition(block.position())
            if outdent:
                text = block.text()
                if text.startswith("\t"):
                    k = 1
                else:
                    k = min(4, len(text) - len(text.lstrip(" ")))
                c.setPosition(block.position() + k, QTextCursor.MoveMode.KeepAnchor)
                c.removeSelectedText()
            else:
                c.insertText("\t")
        c.endEditBlock()
        self.setTextCursor(self._select_blocks(first, last))

    def insert_datetime(self) -> None:
        self.textCursor().insertText(datetime.now().strftime("%Y-%m-%d %H:%M"))

    def go_to_line(self, line: int) -> None:
        block = self.document().findBlockByNumber(max(0, line - 1))
        c = QTextCursor(block)
        self.setTextCursor(c)
        self.centerCursor()
        self.setFocus()

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_Control and self._hover_link:
            self._set_hover_link(self.link_at(self.viewport().mapFromGlobal(QCursor.pos())), True)
        has_multi = self.textCursor().hasSelection() and " " in self.textCursor().selectedText()
        if key == Qt.Key.Key_Tab and has_multi and not mods & Qt.KeyboardModifier.ControlModifier:
            self.indent()
            return
        if key == Qt.Key.Key_Backtab:
            self.indent(outdent=True)
            return
        if mods == Qt.KeyboardModifier.AltModifier and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.move_lines(-1 if key == Qt.Key.Key_Up else 1)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not mods:
            # 前の行の字下げを引き継ぐ
            line = self.textCursor().block().text()
            lead = line[: len(line) - len(line.lstrip(" \t"))]
            super().keyPressEvent(event)
            if lead:
                self.textCursor().insertText(lead)
            return
        super().keyPressEvent(event)

    # ---- 位置の変換 -------------------------------------------------------

    def text_and_cursor(self) -> tuple[str, int]:
        text = self.toPlainText()
        return text, textops.from_utf16(text, self.textCursor().position())

    def select_span(self, text: str, start: int, end: int) -> tuple[int, int]:
        s16, e16 = textops.to_utf16(text, [start, end])
        c = self.textCursor()
        c.setPosition(s16)
        c.setPosition(e16, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)
        self.ensureCursorVisible()
        return s16, e16


class FindBar(QFrame):
    """エディタの上に出す検索・置換のバー。Esc で閉じる。"""

    message = Signal(str)

    def __init__(self, editor: TextEditor, parent=None):
        super().__init__(parent)
        self.setObjectName("findbar")
        self.editor = editor
        self._spans: list[tuple[int, int]] = []  # コードポイント

        self.find_edit = QLineEdit(placeholderText="検索")
        self.replace_edit = QLineEdit(placeholderText="置換後")
        self.case_box = QCheckBox("大/小文字を区別")
        self.word_box = QCheckBox("単語単位")
        self.regex_box = QCheckBox("正規表現")
        self.count_label = QLabel("")
        self.count_label.setObjectName("chip")
        self.count_label.setMinimumWidth(90)
        prev_btn = QPushButton("▲ 前へ")
        next_btn = QPushButton("▼ 次へ")
        self.replace_btn = QPushButton("置換")
        self.replace_all_btn = QPushButton("すべて置換")
        close_btn = QPushButton("× 閉じる")
        for b, tip in ((prev_btn, "Shift+F3 / Shift+Enter"), (next_btn, "F3 / Enter"), (close_btn, "Esc")):
            b.setToolTip(tip)

        row1 = QHBoxLayout()
        row1.addWidget(self.find_edit, 1)
        row1.addWidget(prev_btn)
        row1.addWidget(next_btn)
        row1.addWidget(self.count_label)
        row1.addWidget(close_btn)
        self.row2 = QWidget()
        r2 = QHBoxLayout(self.row2)
        r2.setContentsMargins(0, 0, 0, 0)
        r2.addWidget(self.replace_edit, 1)
        r2.addWidget(self.replace_btn)
        r2.addWidget(self.replace_all_btn)
        row3 = QHBoxLayout()
        row3.addWidget(self.case_box)
        row3.addWidget(self.word_box)
        row3.addWidget(self.regex_box)
        row3.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        lay.addLayout(row1)
        lay.addWidget(self.row2)
        lay.addLayout(row3)

        self.find_edit.textChanged.connect(lambda: self.refresh(move=True))
        for box in (self.case_box, self.word_box, self.regex_box):
            box.toggled.connect(lambda _=False: self.refresh(move=True))
        self.find_edit.returnPressed.connect(self.find_next)
        self.replace_edit.returnPressed.connect(self.replace_one)
        prev_btn.clicked.connect(self.find_prev)
        next_btn.clicked.connect(self.find_next)
        self.replace_btn.clicked.connect(self.replace_one)
        self.replace_all_btn.clicked.connect(self.replace_all)
        close_btn.clicked.connect(self.close_bar)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self.close_bar,
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Shift+Return"), self.find_edit, self.find_prev,
                  context=Qt.ShortcutContext.WidgetShortcut)
        editor.textChanged.connect(self._on_text_changed)
        self.hide()

    def options(self) -> FindOptions:
        return FindOptions(self.find_edit.text(), self.case_box.isChecked(),
                           self.word_box.isChecked(), self.regex_box.isChecked())

    def open_bar(self, replace: bool) -> None:
        self.row2.setVisible(replace)
        sel = self.editor.textCursor().selectedText()
        if sel and " " not in sel:
            self.find_edit.setText(sel)
        self.show()
        self.find_edit.setFocus()
        self.find_edit.selectAll()
        self.refresh(move=False)

    def close_bar(self) -> None:
        self.hide()
        self.editor.set_find_spans([], None)
        self.editor.setFocus()

    def _on_text_changed(self) -> None:
        if self.isVisible():
            self.refresh(move=False)

    def refresh(self, move: bool) -> None:
        text = self.editor.toPlainText()
        try:
            self._spans = textops.find_all(text, self.options())
            self.find_edit.setStyleSheet("")
        except re.error as exc:
            self._spans = []
            self.find_edit.setStyleSheet("background:#fde2e1;")
            self.count_label.setText("式の誤り")
            self.find_edit.setToolTip(str(exc))
            self.editor.set_find_spans([], None)
            return
        self.find_edit.setToolTip("")
        current = None
        if move and self._spans:
            _, pos = self.editor.text_and_cursor()
            sel_start = textops.from_utf16(text, self.editor.textCursor().selectionStart())
            start_from = min(pos, sel_start)
            current = next((s for s in self._spans if s[0] >= start_from), self._spans[0])
            self.editor.select_span(text, *current)
        self._show(text, current)

    def _show(self, text: str, current: tuple[int, int] | None) -> None:
        flat = [p for s in self._spans[:5000] for p in s]
        conv = textops.to_utf16(text, flat)
        spans16 = list(zip(conv[0::2], conv[1::2]))
        cur16 = None
        idx = 0
        if current:
            idx = self._spans.index(current) + 1
            cur16 = tuple(textops.to_utf16(text, list(current)))
        n = len(self._spans)
        if not self.find_edit.text():
            self.count_label.setText("")
        elif n == 0:
            self.count_label.setText("見つかりません")
        else:
            self.count_label.setText(f"{idx} / {n} 件" if idx else f"{n} 件")
        self.editor.set_find_spans(spans16, cur16)

    def _current_selection(self, text: str) -> tuple[int, int] | None:
        c = self.editor.textCursor()
        if not c.hasSelection():
            return None
        s = textops.from_utf16(text, c.selectionStart())
        e = textops.from_utf16(text, c.selectionEnd())
        return (s, e) if (s, e) in self._spans else None

    def find_next(self) -> None:
        self._step(+1)

    def find_prev(self) -> None:
        self._step(-1)

    def _step(self, direction: int) -> None:
        if not self.isVisible():
            self.open_bar(replace=False)
            return
        text = self.editor.toPlainText()
        if not self._spans:
            self.refresh(move=False)
            if not self._spans:
                return
        c = self.editor.textCursor()
        if direction > 0:
            pos = textops.from_utf16(text, c.selectionEnd())
            selected = self._current_selection(text)
            target = next((s for s in self._spans if s[0] >= pos and s != selected), None)
            wrapped = target is None
            target = target or self._spans[0]
        else:
            pos = textops.from_utf16(text, c.selectionStart())
            target = next((s for s in reversed(self._spans) if s[1] <= pos and s[0] < pos), None)
            wrapped = target is None
            target = target or self._spans[-1]
        self.editor.select_span(text, *target)
        self._show(text, target)
        if wrapped and len(self._spans) > 1:
            self.message.emit("先頭（末尾）に戻って検索しました")

    def replace_one(self) -> None:
        text = self.editor.toPlainText()
        cur = self._current_selection(text)
        if cur is None:
            self.find_next()
            return
        opts = self.options()
        new = textops.expand_replacement(opts, text[cur[0] : cur[1]], self.replace_edit.text())
        c = self.editor.textCursor()
        c.insertText(new)
        self.editor.setTextCursor(c)
        self.refresh(move=False)
        self.find_next()

    def replace_all(self) -> None:
        text = self.editor.toPlainText()
        opts = self.options()
        try:
            spans = textops.find_all(text, opts, limit=10**9)
        except re.error:
            return
        if not spans:
            self.message.emit("置換するものが見つかりません")
            return
        repl = self.replace_edit.text()
        flat = [p for s in spans for p in s]
        conv = textops.to_utf16(text, flat)
        spans16 = list(zip(conv[0::2], conv[1::2]))
        c = QTextCursor(self.editor.document())
        c.beginEditBlock()  # 元に戻す 1 回で全部戻る
        for (s, e), (s16, e16) in zip(reversed(spans), reversed(spans16)):
            c.setPosition(s16)
            c.setPosition(e16, QTextCursor.MoveMode.KeepAnchor)
            c.insertText(textops.expand_replacement(opts, text[s:e], repl))
        c.endEditBlock()
        self.refresh(move=False)
        self.message.emit(f"{len(spans)} 件を置換しました（Ctrl+Z で戻せます）")


MIN_PX, MAX_PX, DEFAULT_PX = 10, 48, 16


def even_px(px: int) -> int:
    px = max(MIN_PX, min(MAX_PX, int(px)))
    return px + (px % 2)


def monospace_font(px: int) -> QFont:
    """等幅（BIZ UDゴシック、無ければ MS ゴシック）。大きさは偶数ピクセル。"""
    f = QFont("BIZ UDGothic")
    if "BIZ UDGothic" not in QFontDatabase.families():
        f = QFont("MS Gothic")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPixelSize(even_px(px))
    return f
