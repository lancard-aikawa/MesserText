"""起動。`messertext [--vault パス]`"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .config import Config, default_vault_path
from .ui.main_window import MainWindow
from .ui.style import STYLESHEET
from .version import __version__, asset

APP_ID = "Lancard.MesserText"


def _set_app_user_model_id() -> None:
    """タスクバーで python / pythonw の仲間ではなく、MesserText として独立させる。
    これが無いと、cmd（pythonw）起動ではタスクバーに Python のアイコンが出て見分けにくかった（2026-11-02）。"""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="messertext", description="乱雑なメモとシークレットを、気軽に分けて置いておく")
    parser.add_argument("--vault", type=Path, help="保管庫のファイル（既定は前回のもの、無ければ %%APPDATA%%\\MesserText\\vault.messer）")
    args = parser.parse_args(argv)

    config = Config()
    vault_path = args.vault or (Path(config["vault_path"]) if config["vault_path"] else default_vault_path())

    _set_app_user_model_id()  # 窓を作る前に
    app = QApplication(sys.argv[:1])
    app.setApplicationName("MesserText")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(asset("messertext.ico"))))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    win = MainWindow(config, vault_path.expanduser(), remember_path=args.vault is None)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
