"""縦書きの並べ方（ui/vertical.layout）。字の幅は、半角を 0.5 マスとして数える。"""

import unittest

from messertext.ui.vertical import layout

EM = 10.0


def half(s: str) -> float:
    return len(s) * EM / 2


def lay(text: str, rows: int, upright: bool = False):
    return layout(text, rows, EM, half, upright)


class LayoutTest(unittest.TestCase):
    def test_each_line_starts_a_column_and_wraps(self):
        cells, cols = lay("あいうえお\nか", 3)
        self.assertEqual(cols, 3)
        self.assertEqual([(c.text, c.col, c.row) for c in cells],
                         [("あ", 0, 0), ("い", 0, 1), ("う", 0, 2), ("え", 1, 0), ("お", 1, 1), ("か", 2, 0)])
        self.assertEqual(cells[-1].i, 6)  # 位置は改行も数えた本文の中の位置

    def test_empty_line_takes_a_column(self):
        _, cols = lay("あ\n\nい", 5)
        self.assertEqual(cols, 3)

    def test_two_digits_upright_in_one_cell(self):
        cells, _ = lay("11月2026年", 10)
        kinds = [(c.text, c.kind) for c in cells]
        self.assertIn(("11", "tcy"), kinds)  # 2 桁までは縦中横
        self.assertIn(("2026", "rot"), kinds)  # 3 桁以上は寝かせる

    def test_latin_is_rotated_and_split_by_column(self):
        cells, cols = lay("abcdefgh", 2)  # 1 列に 4 字
        self.assertEqual([(c.text, c.col, c.kind) for c in cells], [("abcd", 0, "rot"), ("efgh", 1, "rot")])
        self.assertEqual(cols, 2)
        self.assertEqual((cells[1].i, cells[1].j), (4, 8))

    def test_upright_latin_one_per_cell(self):
        # github・CloudFlare・20261102 を立てたい（2026-11-02）
        cells, _ = lay("github 20261102年11月(x)", 40, upright=True)
        got = [(c.text, c.kind) for c in cells]
        self.assertEqual(got[:6], [(ch, "uph") for ch in "github"])
        self.assertEqual(got[6], (" ", "blank"))
        self.assertEqual(got[7:15], [(ch, "uph") for ch in "20261102"])  # 3 桁以上の数字も 1 字ずつ
        self.assertIn(("11", "tcy"), got)  # 2 桁までは縦中横のまま
        self.assertEqual(got[-3:], [("(", "rot"), ("x", "uph"), (")", "rot")])  # 括弧は寝かせる

    def test_upright_latin_wraps_by_char(self):
        cells, cols = lay("CloudFlare", 4, upright=True)
        self.assertEqual(cols, 3)
        self.assertEqual("".join(c.text for c in cells if c.col == 1), "dFla")

    def test_period_hangs_below_the_column(self):
        cells, cols = lay("あいう。", 3)
        last = cells[-1]
        self.assertEqual((last.text, last.col, last.row), ("。", 0, 3))  # 次の列の頭に行かない
        self.assertEqual(cols, 1)

    def test_tab_and_fullwidth_space_are_blank(self):
        cells, _ = lay("\tあ　い", 10)
        self.assertEqual([c.kind for c in cells], ["blank", "up", "blank", "up"])
        self.assertEqual(cells[1].row, 2)


if __name__ == "__main__":
    unittest.main()
