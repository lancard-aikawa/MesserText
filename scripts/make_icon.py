"""アプリのアイコンを描いて src/messertext/assets/ に書き出す（messertext.ico と messertext.png）。

  uv run python scripts/make_icon.py

橙の角丸の四角に、白いメモ用紙（行の線）と濃い色の錠前。タスクバーで青系のアイコンが多いので、橙で見分ける。
16〜24px は錠前を描くと潰れるので、用紙だけにする。ICO は大きさごとの PNG を束ねて自前で書く（Qt の ico 書き出しに頼らない）。
"""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

OUT = Path(__file__).resolve().parents[1] / "src" / "messertext" / "assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def draw(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 256  # 256 を基準に描いて縮める

    # 背景: 橙の角丸
    bg = QLinearGradient(0, 0, 0, size)
    bg.setColorAt(0, QColor("#ff9a3c"))
    bg.setColorAt(1, QColor("#e25c12"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(bg))
    m = 8 * s if size >= 32 else 0.5
    p.drawRoundedRect(QRectF(m, m, size - 2 * m, size - 2 * m), 52 * s, 52 * s)

    small = size <= 24
    # 用紙（右上を折った白い紙）
    if small:
        x0, y0, w, h, fold = 46 * s, 34 * s, 164 * s, 188 * s, 44 * s
    else:
        x0, y0, w, h, fold = 52 * s, 36 * s, 140 * s, 172 * s, 40 * s
    sheet = QPainterPath()
    sheet.moveTo(x0, y0)
    sheet.lineTo(x0 + w - fold, y0)
    sheet.lineTo(x0 + w, y0 + fold)
    sheet.lineTo(x0 + w, y0 + h)
    sheet.lineTo(x0, y0 + h)
    sheet.closeSubpath()
    p.setBrush(QColor("#ffffff"))
    p.drawPath(sheet)
    corner = QPainterPath()
    corner.moveTo(x0 + w - fold, y0)
    corner.lineTo(x0 + w - fold, y0 + fold)
    corner.lineTo(x0 + w, y0 + fold)
    corner.closeSubpath()
    p.setBrush(QColor("#ffd2ad"))
    p.drawPath(corner)

    # 行の線（乱雑なメモらしく長さを揃えない）
    line_w = max(1.0, 12 * s)
    pen = QPen(QColor("#e25c12"), line_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    rows = ((0.62, 0), (0.80, 1), (0.48, 2), (0.70, 3)) if not small else ((0.70, 0), (0.80, 1), (0.55, 2))
    gap = (h - fold - 30 * s) / (len(rows) + (0 if small else 1))
    for ratio, i in rows:
        y = y0 + fold + 6 * s + gap * i
        p.drawLine(QPointF(x0 + 22 * s, y), QPointF(x0 + 22 * s + (w - 44 * s) * ratio, y))

    if not small:
        # 錠前（右下。用紙からはみ出させて、シークレットを表す）
        bx, by, bw, bh = 140 * s, 136 * s, 92 * s, 78 * s
        p.setPen(QPen(QColor("#ffffff"), 10 * s))
        p.setBrush(QColor("#2b2f3a"))
        shackle = QPainterPath()
        sx, sw = bx + 18 * s, bw - 36 * s
        shackle.moveTo(sx, by + 4 * s)
        shackle.lineTo(sx, by - 18 * s)
        shackle.arcTo(QRectF(sx, by - 18 * s - sw / 2, sw, sw), 180, -180)
        shackle.lineTo(sx + sw, by + 4 * s)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#ffffff"), 26 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawPath(shackle)
        p.setPen(QPen(QColor("#2b2f3a"), 14 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawPath(shackle)
        p.setPen(QPen(QColor("#ffffff"), 6 * s))
        p.setBrush(QColor("#2b2f3a"))
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 12 * s, 12 * s)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffb066"))
        p.drawEllipse(QPointF(bx + bw / 2, by + bh * 0.45), 9 * s, 9 * s)
        p.drawRect(QRectF(bx + bw / 2 - 4 * s, by + bh * 0.45, 8 * s, 20 * s))
    p.end()
    return img


def png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def write_ico(path: Path, images: list[QImage]) -> None:
    pngs = [png_bytes(i) for i in images]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries = b""
    for img, data in zip(images, pngs):
        w = img.width() if img.width() < 256 else 0  # 256 は 0 と書く決まり
        entries += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    path.write_bytes(header + entries + b"".join(pngs))


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])  # noqa: F841
    OUT.mkdir(parents=True, exist_ok=True)
    images = [draw(n) for n in SIZES]
    write_ico(OUT / "messertext.ico", images)
    images[-1].save(str(OUT / "messertext.png"))
    # 見比べ用（タスクバーの大きさを並べた一枚）。リポジトリには入れない
    if len(sys.argv) > 1:
        sheet = QImage(sum(SIZES) + 10 * len(SIZES), 270, QImage.Format.Format_ARGB32)
        sheet.fill(QColor("#202020"))
        p = QPainter(sheet)
        x = 5
        for img in images:
            p.drawImage(x, 5, img)
            x += img.width() + 10
        p.end()
        sheet.save(sys.argv[1])
    print("wrote", OUT / "messertext.ico")
    return 0


if __name__ == "__main__":
    sys.exit(main())
