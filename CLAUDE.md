# MesserText

PySide6 のデスクトップアプリ。メモとシークレットを、暗号化した 1 ファイル（保管庫）に置く。

- 構成: `crypto.py`（ファイル形式）・`store.py`（保管庫とメモ）・`search.py`（絞り込みと検索語）・`textops.py`（エディタの検索置換。Qt に依存しない）・`ui/`（画面）
- 実行時の依存は `pyside6-essentials` と `cryptography` だけ。テストは `unittest`（`uv run python -m unittest discover -s tests`）。`tests/test_ui.py` は本物の画面を組んで操作する
- **メモの中身を平文で書き出すのは「平文でエクスポート」だけ。**設定（`config.json`）やログに本文・タイトル・鍵をそのまま書かない（鍵は DPAPI で包む）
- **シークレットの本文を、エディタで「表示」した時以外に出さない。**メモの名前は `Note.display_title` を通す（題が空のシークレットは本文 1 行目ではなく「(シークレット)」になる）。複製の名前・お知らせ・確認の画面で本文 1 行目が出ていた（2026-11-02、`test_secret_body_not_leaked_by_duplicate_or_banner`）。本文から名前を作る処理を新しく書かない
- **データを失わないための 3 つの仕組み（2026-11-02、`tests/test_safety.py`）。保存まわりを触るときは壊さない**
  - 二重起動: 2 つ目の起動は窓を開かず、`QLocalServer`（保管庫と利用者ごとの名前）で 1 つ目を前に出して終わる（`app.py`）。それでも同じ保管庫に 2 つ目が来たら、`instance.VaultLock`（`<保管庫>.lock` の先頭 1 バイトの OS ロック）で開かせない。2 つで書くと後から保存した方が前の変更を丸ごと消した
  - 外での書き換え（OneDrive の 2 台など）: `Vault.save` は、ファイルが最後の読み書きから変わっていたら上書きせず `merge_from_disk` で合流する。基準（`_base`）・手元・ファイルの 3 つでメモ単位に決め、両方で変えたメモはファイル側を採って手元を「（競合）」の別のメモで残す。合流で Note を差し替えず `assign` で中身を入れ替える（画面が参照を持っている）。鍵が合わない形に置き換わったら `VaultReplaced` で止め、画面は手元を `<名前>.競合-日時.messer` に逃がす。開いているあいだは `DISK_CHECK_MS` ごとに見に行く
  - 履歴: 保存のたびに、題か本文が変わったメモの前の版を `Note.history` に積む（`HISTORY_INTERVAL` で間引き、`HISTORY_LIMIT` 版まで）。版を戻すときは、いまの中身も積む。保管庫の形式は 2（history を足した）。`_base` は合流の基準なので、履歴のために書き換えない
  - 2 つ目の起動の相手確かめ: 1 つ目はつながった相手に PID を送り、2 つ目は `GetNamedPipeServerProcessId` で持ち主の PID と、同じセッションか・同じユーザー（トークンの SID、`_process_user_sid`）かを確かめてから「前に出して」を送る（`_pipe_server_ok`）。パイプの名前は予想できるので、確かめないと先に名乗った別のプログラムに従って起動しなくなる（2026-11-02 の指摘）。確かめられなければふつうに起動する（ロックが二重の書き込みを止める）。`AllowSetForegroundWindow` は確かめた PID にだけ。テストは呼ぶ側を別のプロセスで動かす（同じプロセスだと返事を待って固まる）
- **エディタはメモごとに文書（QTextDocument）を持ち、`show_document` で差し替える。**`setPlainText` で入れ直すと元に戻すの履歴が消えていた（2026-11-02、`test_undo_survives_switching_notes`）。文書は最近の `DOC_CACHE_LIMIT` 件。外での変更や履歴から戻した中身は、`_doc_for` が元に戻せる形で入れる。フォント・タブ幅・折り返しは文書側の設定なので、差し替えのたびに付け直す。ロック・保管庫の切り替えでは文書を捨てる（`_drop_docs`）。カーソルとスクロールの位置はメモの id ごとに設定（`cursor_positions`）に覚える。位置の数字だけで中身は書かない
- **縦書きは読むだけの表示（`ui/vertical.py`）で、直すのは横書きのエディタ。**Qt に縦書きの組版は無い（QTBUG-529）ので 1 字ずつ並べて描く。約物はフォントの OpenType `vert`（`QFont.setFeature`）で縦用の字形にする。BIZ UDゴシックの vert では小書きのかなが寄らないので自前でずらす。半角の英数字は既定で 1 字ずつ立てる（github・20261102 を立てたい、2026-11-02。寝かせていたのを「フォントが縦書きに対応していない」と受け取られた。フォントではなく並べ方の決め）。括弧・ハイフンは寝かせ、. , : ; は半マス。寝かせる形は設定 `vertical_rotate_latin`。並べ方は `layout()`（Qt に依存しない部分。`tests/test_vertical.py`）。印は `Note.vertical`。形式の版は上げていない（古い版は読み捨てるだけで開ける）。シークレットを伏せているあいだとロック中は、表示に中身を置かない（`test_vertical_view_hides_secret_and_clears_on_lock`）。エディタを操作するメニューは `_on_editor` で包み、縦書きの表示中なら先にエディタへ移る。10 万字で並べ直しに約 0.5 秒かかるので、並べ直すのは高さ・中身・大きさが変わったときだけ。描画と位置の判定は見えている列だけ
- 縦書きや言語・フレームワークの比較は `C:\work\claude\archive\python-gui-dev\`。縦のまま打つ必要が出たら pywebview（CSS の `writing-mode`）が候補。画面を書き直すことになり、日本語入力の確認も要る
- 空白の印（全角スペース・タブ・行末の空白）は `textops.whitespace_marks` で決め、エディタの `paintEvent` で描く。文中の半角スペースには付けない
- 保管庫のヘッダの scrypt の値は、鍵を作る前に `crypto.read_params` で範囲を確かめる（細工・破損したファイルで固まる・メモリを使い切るのを防ぐ）。既定の値を変えるときは `MIN_LOG2_N`〜`MAX_LOG2_N` と `MAX_KDF_MEMORY` の中に収める
- 保管庫の形式を変えるときは `store.FORMAT_VERSION` を上げ、古い版を読めるようにする。知らないキーは読み捨てる（`Note.from_dict`）
- テストで scrypt を重いまま回さない。`KdfParams.new` を `log2_n=10` に差し替える（`tests/test_core.py` の `FastKdf`）
- エディタの位置: Qt の `QTextCursor` は UTF-16 単位、Python の文字列はコードポイント単位。`textops.to_utf16` / `from_utf16` を通す（絵文字でずれる）
- 一覧と絞り込みは常に出さない（出しっぱなしだとエディタが狭い、2026-10-26 の指摘）。出し入れは `set_list_visible` に集め、探す操作（検索欄への入力・タブの切り替え・削除のあと）で出し、開く操作（ダブルクリック・Enter・新しいメモ）で隠す。開いているメモが無いときは隠さない（`test_list_shows_only_when_needed`）
- **メモが絞り込みで一覧から消えたままにしない。**「シークレットだけ」・期間などが掛かったまま新しいメモを作ると、保存済みなのに一覧に出なかった（2026-10-26）。作るとき（`new_note` / `duplicate_note`）は `_show_even_if_filtered` で当てはまらない絞り込みを外す。開いているメモが絞り込みで外れたら、一覧の上の `hidden_banner` で知らせる。一覧を出すたびに作り直す（`set_list_visible`）
- テストで `QTest.keyClicks` に日本語を渡さない。プロセスが何も出さずに落ちた（exit 127、2026-10-26）。`setText` と `textEdited.emit` を使う
- 一覧を作り直す（`refilter`）ときに、開いているメモを `_load_note` で読み直さない。本文を入れ直すと元に戻す履歴とカーソルが消える（`test_refilter_keeps_undo`）
- 画面の見た目は `ui/style.py`。押せる部品は枠と塗り・hover・指のカーソル（`apply_pointer_cursors`）。新しく作ったダイアログにも `apply_pointer_cursors` をかける
- **選択の色は QSS で明示する。**QComboBox に背景を付けた QSS の下では、編集できない combo の一覧で選択中の行が白地に白文字になった（2026-10-26）。`apply_pointer_cursors` が combo の delegate を `QStyledItemDelegate` に替えている（`test_combo_popups_use_styled_delegate`）。ポップアップの見た目は `widget.grab()` では写らないので、`combo.view().window().grab()` や `menu.grab()` で確かめる
- **エディタは等幅（BIZ UDゴシック）で、大きさは偶数ピクセル。**目盛り（1 桁＝半角 1 文字、全角は 2 桁）と縦線がこれを前提にしている。
  - QSS の `QWidget { font-family }` がエディタにも効き、`setFont` した等幅を Yu Gothic UI で上書きしていた（2026-10-26 まで気づかなかった）。エディタは `objectName="body"` にして QSS で等幅を指定している
  - ポイントで指定すると、11pt で半角 8px・全角 15px になり 2 倍にならない。偶数ピクセルなら必ず 2 倍（10〜32px で実測）。拡大・縮小は 2px ずつ（`even_px`）
  - `test_ruler_matches_text_width` が、フォントの種類と、半角・全角・タブの行末が目盛りに合うかを見ている。150% などの拡大率の画面では未確認
- エディタの選択は非アクティブでも同じ色にしてある（検索バーに入力中も、いまの一致が見えるように）
- 「この PC で記憶」のときは、ロック（Ctrl+L・自動ロック）からの再開でもパスワードを聞かない（`GatePage.recall`。聞いていたら「再開時に聞かれる」と指摘された、2026-10-26）。記憶した鍵で開ける人は再起動しても開けるので、守りは変わらない。記憶していなければ再開にもパスワードが要る（`test_resume_without_password_when_remembered`）
- **起動は `run-messertext.cmd`。**`.venv\Scripts\pythonw.exe` も、uv が作る `.venv\Scripts\messertext.exe`（中で .venv の pythonw.exe を呼ぶ）も、黒い窓を出す（2026-10-26。`messertext.exe` 自体の subsystem が GUI でも、子が出す）。cmd は .venv の Python で `sys.base_prefix` の `pythonw.exe` を求め、`scripts/messertext-launch.py`（.venv の site-packages と src を足す）を動かす（`test_launcher_does_not_use_venv_console_launchers`）。確かめるときは、起動後に見えている窓の題名を全部見る（子のプロセスの窓まで）
- VS Code からは `.vscode/launch.json`（debugpy で `python -m messertext`、`console: internalConsole`）で起動する。コマンドの名前・引数を変えたら launch.json と tasks.json も直す
- cmd の `for /f ... in ('"%X%" -c "..."')` は先頭の引用符が剥がされて失敗する。`('call "%X%" -c "..."')` と書く
- 窓を出す前（記憶した鍵で起動したとき）にタブを作り直すと、タブ欄が高さ 0 で残って見えなかった。`_rebuild_tabs` の最後で `updateGeometry()` を呼ぶ（`test_tabs_visible_when_opened_by_remembered_key`）
- **版は `version.py` の `__version__` と `pyproject.toml` の両方を上げる**（`test_version_matches_pyproject`）。窓の右下と題名、ヘルプ → バージョン情報に、版と「ソースか exe か・いつのコードか」を出す（ソースは src の最終更新時刻、exe は `scripts/write_build_info.py` が書く作成日時とコミット）。「直したのに反映されない」と言われたら、まずここを見てもらう
- アイコンは `scripts/make_icon.py` で描いて `src/messertext/assets/` に書き出す（手で描かない）。exe には `--icon` で埋め込み、`--add-data` で assets を同梱する。タスクバーで Python の仲間にならないよう、`app.py` が窓を作る前に `SetCurrentProcessExplicitAppUserModelID` を呼ぶ（無いと pythonw 起動のタスクバーが Python のアイコンになる）
- `scripts/*.cmd` / `*.ps1` を足すなら ASCII だけ・CRLF で書く
