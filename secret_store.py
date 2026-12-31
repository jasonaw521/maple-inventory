"""
Keeps the mesos.watch API token (and the Cozy Markets key) encrypted with Windows DPAPI (CryptProtectData,
tied to the Windows user), in mesos_token.bin next to the app. The file is in
.gitignore and useless on another account or PC. The token is never logged.
Functions only.
"""

import ctypes
import ctypes.wintypes as wt
from pathlib import Path

TOKEN_FILE = Path(__file__).resolve().parent / "mesos_token.bin"
COZY_FILE = Path(__file__).resolve().parent / "cozy_key.bin"     # Cozy Markets key, same way
ENTROPY = b"maple-inventory mesos.watch token"


class _Blob(ctypes.Structure):                      # DATA_BLOB (ctypes needs a Structure)
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _call(function, data):
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    source, keep1 = _blob(data)
    entropy, keep2 = _blob(ENTROPY)
    out = _Blob()
    if not function(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0,
                    ctypes.byref(out)):
        raise OSError("Windows could not encrypt/decrypt the token")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def protect(data):
    return _call(ctypes.windll.crypt32.CryptProtectData, data)


def unprotect(data):
    return _call(ctypes.windll.crypt32.CryptUnprotectData, data)


def save_token(token, path=None):
    path = Path(path or TOKEN_FILE)
    path.write_bytes(protect(token.strip().encode("utf-8")))


def load_token(path=None):
    """The token, or None (none saved / can't be read on this account)."""
    path = Path(path or TOKEN_FILE)
    try:
        return unprotect(path.read_bytes()).decode("utf-8") or None
    except (OSError, ValueError):
        return None


def forget_token(path=None):
    Path(path or TOKEN_FILE).unlink(missing_ok=True)
