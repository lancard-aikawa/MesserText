"""PyInstaller の入口。パッケージの中の __main__.py は相対 import なので、ここから呼ぶ。"""

import sys

from messertext.app import main

sys.exit(main())
