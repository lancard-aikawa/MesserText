"""起動・ビルド用の .cmd の文字コードと改行（cmd が読み違えないように）"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ScriptEncodingTest(unittest.TestCase):
    def test_cmd_is_ascii_crlf(self):
        # cmd は .cmd を cp932 として読むので、UTF-8 の日本語や LF だけの改行があると行が崩れる
        batches = [*ROOT.glob("*.cmd"), *ROOT.glob("*.bat"),
                   *(ROOT / "scripts").glob("*.cmd"), *(ROOT / "scripts").glob("*.bat"),
                   *(ROOT / "scripts").glob("*.ps1")]
        self.assertIn(ROOT / "run-messertext.cmd", batches)
        self.assertIn(ROOT / "scripts" / "build-exe.cmd", batches)
        for p in batches:
            raw = p.read_bytes()
            with self.subTest(p.name):
                self.assertTrue(raw.isascii(), f"{p.name} は ASCII だけにする（コメントも英語）")
                self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), f"{p.name} は CRLF にする")


class LauncherTest(unittest.TestCase):
    def test_launcher_does_not_use_venv_console_launchers(self):
        # .venv\Scripts\pythonw.exe も messertext.exe も、uv 0.11 ではコンソール用で黒い窓が出る（2026-10-26）
        text = (ROOT / "run-messertext.cmd").read_text(encoding="ascii")
        code = [ln for ln in text.splitlines() if not ln.upper().startswith("REM")]
        self.assertNotIn("Scripts\\pythonw.exe", "\n".join(code))
        self.assertNotIn("Scripts\\messertext.exe", "\n".join(code))
        self.assertIn("sys.base_prefix", text)
        self.assertIn("messertext-launch.py", text)


class VersionTest(unittest.TestCase):
    def test_version_matches_pyproject(self):
        import tomllib

        from messertext import version

        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(version.__version__, data["project"]["version"])

    def test_source_run_reports_source(self):
        from messertext import version

        self.assertIn(version.__version__, version.short_label())
        self.assertIn("ソース", version.short_label())  # テストは src から動く

    def test_icon_is_valid_ico_with_small_and_large(self):
        import struct

        from messertext.version import asset

        raw = asset("messertext.ico").read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", raw, 0)
        self.assertEqual((reserved, kind), (0, 1))
        sizes = {raw[6 + 16 * i] or 256 for i in range(count)}
        self.assertTrue({16, 24, 32, 48, 256} <= sizes, sizes)

    def test_build_bundles_icon(self):
        text = (ROOT / "scripts" / "build-exe.cmd").read_text(encoding="ascii")
        self.assertIn("--icon", text)
        self.assertIn("messertext\\assets", text)
        self.assertIn("write_build_info.py", text)

    def test_build_ships_licenses(self):
        """配る zip に MIT と、Qt / PySide6 の LGPL の条文を入れる（公開リリース、2026-11-02）。"""
        text = (ROOT / "scripts" / "build-exe.cmd").read_text(encoding="ascii")
        self.assertIn("collect_licenses.py", text)
        self.assertIn("MIT License", (ROOT / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn("LESSER GENERAL PUBLIC LICENSE", (ROOT / "licenses" / "LGPL-3.0.txt").read_text(encoding="utf-8"))
        self.assertIn("GNU GENERAL PUBLIC LICENSE", (ROOT / "licenses" / "GPL-3.0.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
