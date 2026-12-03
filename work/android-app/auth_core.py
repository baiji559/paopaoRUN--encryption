"""In-process RFC 6238 TOTP and Windows DPAPI 31-day authorization without spawning external .exe."""
from pathlib import Path
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import json
import math
import os
import socket
import struct
import time

LEASE_SECONDS = 31 * 86400
ENTROPY = b'XbudCampusRunner-v1.3.1-DPAPI-AuthState'
CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ('cbData', wintypes.DWORD),
        ('pbData', ctypes.POINTER(ctypes.c_char)),
    ]


if os.name == 'nt':
    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p


def _make_blob(data: bytes):
    buf = ctypes.create_string_buffer(data if data else b'\x00')
    blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def dpapi_protect(plain: bytes, entropy: bytes = ENTROPY) -> bytes:
    if os.name != 'nt':
        raise RuntimeError('DPAPI 仅支持 Windows 平台。')
    in_blob, _in_buf = _make_blob(plain)
    ent_blob, _ent_buf = _make_blob(entropy)
    out_blob = _DATA_BLOB()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def dpapi_unprotect(cipher: bytes, entropy: bytes = ENTROPY) -> bytes:
    if os.name != 'nt':
        raise RuntimeError('DPAPI 仅支持 Windows 平台。')
    in_blob, _in_buf = _make_blob(cipher)
    ent_blob, _ent_buf = _make_blob(entropy)
    out_blob = _DATA_BLOB()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def now_utc() -> int:
    return int(time.time())


def _machine_name() -> str:
    return (os.environ.get('COMPUTERNAME') or socket.gethostname()).strip()


def has_bundled_secret() -> bool:
    try:
        import _auth_secret
        return bool(getattr(_auth_secret, 'KEY', None))
    except Exception:
        return False


def _load_secret() -> bytes:
    try:
        import _auth_secret
        key = getattr(_auth_secret, 'KEY', None)
        if key:
            return bytes(key)
    except Exception:
        pass
    secret_file = Path(__file__).resolve().parent / 'build/totp_secret.json'
    if secret_file.exists():
        data = json.loads(secret_file.read_text(encoding='utf8'))
        if data.get('secret_hex'):
            return bytes.fromhex(data['secret_hex'])
    raise RuntimeError('未找到内置动态码密钥。')


def compute_totp(step_counter: int, key: bytes) -> str:
    msg = struct.pack('>Q', int(step_counter))
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f'{binary % 1000000:06d}'


def verify_totp_code(raw_code: str, key: bytes | None = None) -> bool:
    if not raw_code or not str(raw_code).strip():
        return False
    code = str(raw_code).strip()
    if len(code) != 6 or not code.isdigit():
        return False
    secret = _load_secret() if key is None else key
    step = now_utc() // 30
    for delta in (-1, 0, 1):
        if hmac.compare_digest(code, compute_totp(step + delta, secret)):
            return True
    return False


def _state_path(data_dir) -> Path:
    return Path(data_dir) / 'auth-state.dat'


def write_protected_state(path: Path, machine: str, issued_utc: int, expires_utc: int, last_seen_utc: int) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (
        f'machine={machine}\n'
        f'issued_utc={int(issued_utc)}\n'
        f'expires_utc={int(expires_utc)}\n'
        f'last_seen_utc={int(last_seen_utc)}\n'
    ).encode('utf8')
    cipher = dpapi_protect(payload, ENTROPY)
    tmp = Path(f'{path}.tmp.{os.getpid()}')
    try:
        tmp.write_bytes(cipher)
        try:
            os.replace(tmp, path)
            return
        except OSError:
            pass
        path.write_bytes(cipher)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def get_status(data_dir) -> dict:
    status = {
        'authorized': False,
        'expires_utc': 0,
        'remaining_seconds': 0,
        'remaining_days': 0,
        'reason': 'not_activated',
    }
    if not data_dir or not str(data_dir).strip():
        return status
    path = _state_path(data_dir)
    if not path.is_file():
        return status
    try:
        plain = dpapi_unprotect(path.read_bytes(), ENTROPY).decode('utf8')
        values = {}
        for line in plain.splitlines():
            if '=' not in line:
                continue
            k, v = line.split('=', 1)
            if k:
                values[k] = v
        machine = values['machine']
        issued_utc = int(values['issued_utc'])
        expires_utc = int(values['expires_utc'])
        last_seen_utc = int(values['last_seen_utc'])
    except Exception:
        status['reason'] = 'invalid_state'
        return status

    if machine.lower() != _machine_name().lower():
        status['reason'] = 'machine_mismatch'
        return status

    now = now_utc()
    if now < issued_utc - 300 or now < last_seen_utc - 3600:
        status['reason'] = 'clock_rollback'
        return status

    if now >= expires_utc:
        status['expires_utc'] = expires_utc
        status['reason'] = 'expired'
        return status

    if now > last_seen_utc + 60:
        try:
            write_protected_state(path, machine, issued_utc, expires_utc, now)
        except Exception:
            pass

    remaining = expires_utc - now
    return {
        'authorized': True,
        'expires_utc': expires_utc,
        'remaining_seconds': remaining,
        'remaining_days': max(1, int(math.ceil(remaining / 86400.0))),
        'reason': 'ok',
    }


def verify_and_activate(data_dir, code: str) -> dict:
    if not verify_totp_code(code):
        return {
            'verified': False,
            'expires_utc': 0,
            'remaining_days': 0,
            'error': '授权验证码无效或已过期，请联系管理员获取最新的 6 位授权验证码。',
        }
    now = now_utc()
    expires = now + LEASE_SECONDS
    write_protected_state(_state_path(data_dir), _machine_name(), now, expires, now)
    return {
        'verified': True,
        'expires_utc': expires,
        'remaining_days': 31,
        'error': '',
    }
