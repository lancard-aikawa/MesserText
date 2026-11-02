"""Windows DPAPI（CryptProtectData）で鍵を「この PC のこのユーザー」に結び付けて保存する。

Windows 以外では available() が False を返し、記憶の機能は出さない。
"""

from __future__ import annotations

import ctypes
import sys

_ENTROPY = b"MesserText vault key v1"


def available() -> bool:
    return sys.platform == "win32"


if sys.platform == "win32":
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _CRYPTPROTECT_UI_FORBIDDEN = 0x1

    def _to_blob(data: bytes) -> tuple[_Blob, ctypes.Array]:
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _call(fn, data: bytes) -> bytes:
        blob_in, _keep1 = _to_blob(data)
        entropy, _keep2 = _to_blob(_ENTROPY)
        blob_out = _Blob()
        ok = fn(
            ctypes.byref(blob_in), None, ctypes.byref(entropy), None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
        )
        if not ok:
            raise OSError(ctypes.GetLastError(), "DPAPI の呼び出しに失敗しました")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)

    def protect(data: bytes) -> bytes:
        return _call(_crypt32.CryptProtectData, data)

    def unprotect(data: bytes) -> bytes:
        return _call(_crypt32.CryptUnprotectData, data)

else:  # pragma: no cover

    def protect(data: bytes) -> bytes:
        raise OSError("DPAPI は Windows でのみ使えます")

    def unprotect(data: bytes) -> bytes:
        raise OSError("DPAPI は Windows でのみ使えます")
