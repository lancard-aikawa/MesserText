"""起動。`messertext [--vault パス]`"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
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


def server_name(vault_path: Path) -> str:
    """保管庫ごと・利用者ごとの名前（Windows では名前付きパイプなので、PC の中で一意にする）。"""
    who = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    key = f"{who}|{str(Path(vault_path).resolve()).lower()}"
    return "MesserText-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _pipe_server_ok(sock: QLocalSocket, claimed_pid: int) -> bool:
    """パイプの持ち主が、名乗ったプロセスで、自分と同じログインのセッションにいるか。
    名前は予想できるので、別のユーザーや別のプログラムが先に名乗ると、確かめないまま「動いている」と
    思い込んで起動しなくなる（2026-11-02 のセキュリティ確認の指摘）。確かめられなければ偽とする。"""
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.windll.kernel32
    real = wintypes.ULONG(0)
    handle = wintypes.HANDLE(int(sock.socketDescriptor()))
    if not k32.GetNamedPipeServerProcessId(handle, ctypes.byref(real)) or real.value != claimed_pid:
        return False
    mine, theirs = wintypes.DWORD(0), wintypes.DWORD(0)
    if not k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(mine)):
        return False
    if not k32.ProcessIdToSessionId(real.value, ctypes.byref(theirs)):
        return False
    return mine.value == theirs.value


def _activate_running(name: str) -> bool:
    """同じ保管庫の MesserText が動いていれば、その窓を前に出してもらって True を返す。
    相手は、つながると自分の PID を送ってくる。確かめられた相手にだけ「前に出して」と送る。"""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(500):
        return False
    try:
        if not sock.waitForReadyRead(1000):
            return False
        try:
            pid = int(bytes(sock.readLine()).strip())
        except ValueError:
            return False
        if not _pipe_server_ok(sock, pid):
            return False
        if sys.platform == "win32":
            import ctypes

            try:
                ctypes.windll.user32.AllowSetForegroundWindow(pid)  # その相手にだけ、窓を前に出すのを許す
            except (AttributeError, OSError):
                pass
        sock.write(b"show\n")
        sock.waitForBytesWritten(500)
        return True
    finally:
        sock.disconnectFromServer()


def _listen(name: str, win: MainWindow) -> QLocalServer:
    server = QLocalServer(win)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)  # 自分のユーザーだけがつなげる
    QLocalServer.removeServer(name)

    def on_connect():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        conn.disconnected.connect(conn.deleteLater)

        def on_read():
            if b"show" in bytes(conn.readAll()):
                win.bring_to_front()

        conn.readyRead.connect(on_read)
        conn.write(f"{os.getpid()}\n".encode("ascii"))
        conn.flush()
        if conn.bytesAvailable():  # つなぐ前に届いていた分（readyRead は鳴らない）
            on_read()

    server.newConnection.connect(on_connect)
    server.listen(name)
    return server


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
    # 2 つ目の起動は窓を開かず、動いている方を前に出して終わる（同じ保管庫を 2 つで書くと変更が消える）
    vault_path = vault_path.expanduser()
    name = server_name(vault_path)
    if _activate_running(name):
        return 0
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    win = MainWindow(config, vault_path, remember_path=args.vault is None)
    _listen(name, win)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
