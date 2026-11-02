"""配る形（dist\\MesserText）に、MesserText と同梱したもののライセンスを置き、zip にする。

build-exe.cmd が PyInstaller のあとに呼ぶ。PySide6 / Qt は LGPL-3.0 なので、条文と、DLL を差し替える
手順と、ソースの在りかを添える（onedir にしているのは差し替えられるようにするため）。
"""

from __future__ import annotations

import shutil
import sys
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from messertext.version import __version__  # noqa: E402

DIST = ROOT / "dist" / "MesserText"
OUT = DIST / "licenses"

# 実行に同梱されるもの（PyInstaller と、その道具の依存は exe に入らない）
PACKAGES = ["pyside6-essentials", "shiboken6", "cryptography", "cffi"]

NOTICE = """MesserText {version} - third-party software
=================================================

MesserText itself is released under the MIT License (MesserText-LICENSE.txt).
This folder also contains the licenses of the software bundled in _internal\\.

| Component | Version | License | Files here |
|---|---|---|---|
{rows}
| Python | {python} | PSF License (includes notices for libffi, OpenSSL, etc.) | Python-LICENSE.txt |
| Microsoft Visual C++ runtime (VCRUNTIME140*.dll, MSVCP140*.dll, api-ms-win-*.dll, ucrtbase.dll) | - | Redistributable under the Visual Studio license terms | - |

Qt and PySide6 (LGPL-3.0)
-------------------------
The Qt libraries (_internal\\PySide6\\Qt6*.dll, plugins\\) and PySide6 / Shiboken6
(_internal\\PySide6\\*.pyd, pyside6.abi3.dll, _internal\\shiboken6\\) are used under the
GNU Lesser General Public License v3 (LGPL-3.0.txt, which refers to GPL-3.0.txt).

- Source code: Qt https://download.qt.io/official_releases/qt/
  PySide6 / Shiboken6 https://code.qt.io/cgit/pyside/pyside-setup.git (tag v{pyside})
- Qt's own third-party components are listed at https://doc.qt.io/qt-6/licenses-used-in-qt.html
- Replacing the libraries: this build is a folder (not a single exe) so that you can
  replace the DLLs and modules under _internal\\PySide6 and _internal\\shiboken6 with your
  own builds of the same version (or a compatible one), or run MesserText from source
  with your own PySide6:  uv sync  then  uv run messertext
  (source: https://github.com/lancard-aikawa/MesserText)
"""


def _license_files(dist: metadata.Distribution) -> list[Path]:
    out = []
    for f in dist.files or []:
        name = f.name.lower()
        if ".dist-info" in str(f) and ("licen" in name or "copying" in name or "notice" in name):
            out.append(Path(dist.locate_file(f)))
    return out


def main() -> int:
    if not DIST.is_dir():
        print("dist\\MesserText not found. Run PyInstaller first.", file=sys.stderr)
        return 1
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copyfile(ROOT / "LICENSE", OUT / "MesserText-LICENSE.txt")
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt"):
        shutil.copyfile(ROOT / "licenses" / name, OUT / name)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", OUT / "Python-LICENSE.txt")

    rows = []
    versions = {}
    for pkg in PACKAGES:
        d = metadata.distribution(pkg)
        versions[pkg] = d.version
        lic = d.metadata.get("License-Expression") or d.metadata.get("License") or "see files"
        copied = []
        for src in _license_files(d):
            if "commercial" in src.name.lower():
                continue  # Qt の商用ライセンスの参照。ここでは LGPL で使う
            dst = f"{pkg}-{src.name}"
            if not dst.lower().endswith(".txt"):
                dst += ".txt"
            shutil.copyfile(src, OUT / dst)
            copied.append(dst)
        if pkg in ("pyside6-essentials", "shiboken6"):
            lic = "LGPL-3.0-only (also GPL-2.0/3.0 or commercial)"
            copied += ["LGPL-3.0.txt", "GPL-3.0.txt"]
        rows.append(f"| {pkg} | {d.version} | {lic} | {', '.join(copied)} |")

    (OUT / "THIRD-PARTY-NOTICES.md").write_text(
        NOTICE.format(version=__version__, rows="\n".join(rows), python=sys.version.split()[0],
                      pyside=versions["pyside6-essentials"]),
        encoding="utf-8", newline="\r\n")
    for name in ("README.md",):
        shutil.copyfile(ROOT / name, DIST / name)

    zpath = ROOT / "dist" / f"MesserText-{__version__}-win64.zip"
    zpath.unlink(missing_ok=True)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(DIST.rglob("*")):
            if p.is_file():
                z.write(p, Path("MesserText") / p.relative_to(DIST))
    print(f"licenses: {OUT}")
    print(f"zip: {zpath} ({zpath.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
