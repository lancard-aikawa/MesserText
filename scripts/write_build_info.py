"""exe を作る前に、作成日時とコミットを src/messertext/_build_info.py に書く（build-exe.cmd が呼ぶ）。

コミットが無い・未コミットの変更があるときもそのまま分かるように書く（例: abc1234+変更あり）。
"""

import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(*args: str) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def main() -> int:
    commit = git("rev-parse", "--short", "HEAD")
    if commit and git("status", "--porcelain", "--", "src"):
        commit += "+変更あり"
    built = datetime.now().isoformat(timespec="seconds")
    out = ROOT / "src" / "messertext" / "_build_info.py"
    out.write_text(
        '"""build-exe.cmd が書く（手で直さない。git には入れない）。"""\n'
        f"BUILT = {built!r}\nCOMMIT = {commit!r}\n",
        encoding="utf-8", newline="\n",
    )
    print("build info:", built, commit or "(no commit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
