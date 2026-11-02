"""窓（コンソール）を出さずに MesserText を動かすための起動役（run-messertext.cmd が使う）

uv 0.11 の .venv\\Scripts\\pythonw.exe と、uv が作る .venv\\Scripts\\messertext.exe（中で .venv の
pythonw.exe を呼ぶ）は、どちらもコンソール用で黒い窓が開く（2026-10-26 確認）。
そこで .venv を作った本体の Python の pythonw.exe でこのファイルを動かし、.venv のパッケージと src を読み込む。

  <base>\\pythonw.exe scripts\\messertext-launch.py [--vault パス]
"""
import site
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
site.addsitedir(str(ROOT / ".venv" / "Lib" / "site-packages"))
sys.path.insert(0, str(ROOT / "src"))

from messertext.app import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
