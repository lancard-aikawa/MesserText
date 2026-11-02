"""保管庫ファイルの暗号化。

形式（すべてリトルエンディアン）:

    MAGIC (8)  b"MESSER\\x00\\x01"
    log2_n (1) scrypt の N の log2
    r (1)      scrypt の r
    p (1)      scrypt の p
    salt (16)
    nonce (12)
    ciphertext (残り)  AES-256-GCM。ヘッダ全体 (MAGIC〜nonce) を AAD にする

鍵は scrypt でパスワードから作る。保存のたびに nonce だけ作り直し、salt は保管庫ごとに固定。
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"MESSER\x00\x01"
HEADER_LEN = len(MAGIC) + 3 + 16 + 12
DEFAULT_LOG2_N = 16
DEFAULT_R = 8
DEFAULT_P = 1


class WrongPassword(Exception):
    """パスワード（鍵）が違うか、ファイルが壊れている。"""


class NotAVault(Exception):
    """MesserText の保管庫ファイルではない。"""


@dataclass(frozen=True)
class KdfParams:
    salt: bytes
    log2_n: int = DEFAULT_LOG2_N
    r: int = DEFAULT_R
    p: int = DEFAULT_P

    @classmethod
    def new(cls) -> "KdfParams":
        return cls(salt=os.urandom(16))

    def pack(self) -> bytes:
        return struct.pack("<BBB", self.log2_n, self.r, self.p) + self.salt


def derive_key(password: str, params: KdfParams) -> bytes:
    kdf = Scrypt(salt=params.salt, length=32, n=1 << params.log2_n, r=params.r, p=params.p)
    return kdf.derive(password.encode("utf-8"))


def read_params(blob: bytes) -> KdfParams:
    if len(blob) < HEADER_LEN or not blob.startswith(MAGIC):
        raise NotAVault("MesserText の保管庫ファイルではありません")
    off = len(MAGIC)
    log2_n, r, p = struct.unpack_from("<BBB", blob, off)
    salt = blob[off + 3 : off + 3 + 16]
    return KdfParams(salt=salt, log2_n=log2_n, r=r, p=p)


def encrypt(plaintext: bytes, key: bytes, params: KdfParams) -> bytes:
    nonce = os.urandom(12)
    header = MAGIC + params.pack() + nonce
    return header + AESGCM(key).encrypt(nonce, plaintext, header)


def decrypt(blob: bytes, key: bytes) -> bytes:
    read_params(blob)  # 形式の確認
    header = blob[:HEADER_LEN]
    nonce = header[-12:]
    try:
        return AESGCM(key).decrypt(nonce, blob[HEADER_LEN:], header)
    except InvalidTag as exc:
        raise WrongPassword("パスワードが違うか、ファイルが壊れています") from exc
