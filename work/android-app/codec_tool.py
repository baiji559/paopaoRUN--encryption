"""All-in-one encryption, bytecode packing, extraction, and decryption helper for CampusRunner v1.3.7."""
import argparse
import base64
import dis
import hashlib
import hmac
import importlib._bootstrap_external as be
import io
import json
import marshal
import os
import socket
import struct
import subprocess
import time
import types
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = Path(__file__).resolve().parent
DPAPI_ENTROPY = 'XbudCampusRunner-v1.3.1-DPAPI-AuthState'

CORE_MODULES = [
    ('bootstrap', APP / 'bootstrap.py'),
    ('bridge_server', APP / 'bridge_server.py'),
    ('auth_core', APP / 'auth_core.py'),
    ('runner_engine', APP / 'runner_engine.py'),
    ('vision_runner', APP / 'vision_runner.py'),
    ('checkpoint_calibration', APP / 'checkpoint_calibration.py'),
    ('campus_profiles', APP / 'campus_profiles.py'),
    ('mumu_bridge', ROOT / 'work/mumu/mumu_bridge.py'),
    ('campus_controller', ROOT / 'work/mumu/campus_controller.py'),
    ('campus_routes', ROOT / 'work/mumu/campus_routes.py'),
    ('campus_vision', ROOT / 'work/mumu/campus_vision.py'),
]


def _run_ps(script: str, extra_env: dict[str, str] | None = None) -> str:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    p = subprocess.run(
        ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', script],
        capture_output=True,
        env=env,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    if p.returncode != 0:
        err = (p.stderr or p.stdout).decode('utf8', 'replace').strip()
        raise RuntimeError(f'PowerShell 执行失败 ({p.returncode}): {err}')
    return p.stdout.decode('utf8', 'replace')


def cmd_pack_pyz(out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for mod_name, src_path in CORE_MODULES:
            src = src_path.read_text(encoding='utf8')
            code = compile(src, f'<xbud>/{mod_name}', 'exec', optimize=2)
            pyc_bytes = be._code_to_timestamp_pyc(code, 0, 0)
            z.writestr(f'{mod_name}.pyc', pyc_bytes)
            entries.append({'module': f'{mod_name}.pyc', 'bytes': len(pyc_bytes), 'source': str(src_path.relative_to(ROOT))})
        secret_file = APP / 'build/totp_secret.json'
        if secret_file.exists():
            secret_hex = json.loads(secret_file.read_text(encoding='utf8'))['secret_hex']
            secret_src = f'KEY = bytes.fromhex({secret_hex!r})\n'
            secret_code = compile(secret_src, '<xbud>/_auth_secret', 'exec', optimize=2)
            secret_pyc = be._code_to_timestamp_pyc(secret_code, 0, 0)
            z.writestr('_auth_secret.pyc', secret_pyc)
            entries.append({'module': '_auth_secret.pyc', 'bytes': len(secret_pyc), 'source': 'build/totp_secret.json'})
    print(json.dumps({'packed': str(out_path), 'modules': entries}, ensure_ascii=False, indent=2))


def _disassemble_recursive(code: types.CodeType, out: io.StringIO, depth: int = 0) -> None:
    indent = '  ' * depth
    out.write(f'{indent}=== CodeObject {code.co_name} (file={code.co_filename}, line={code.co_firstlineno}) ===\n')
    out.write(f'{indent}names={code.co_names}\n')
    out.write(f'{indent}varnames={code.co_varnames}\n')
    for line in dis.Bytecode(code).dis().splitlines():
        out.write(f'{indent}{line}\n')
    out.write('\n')
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            _disassemble_recursive(c, out, depth + 1)


def cmd_unpack_pyz(pyz_path: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    pyc_dir = out_dir / 'pyc'
    dis_dir = out_dir / 'disassembly'
    pyc_dir.mkdir(parents=True, exist_ok=True)
    dis_dir.mkdir(parents=True, exist_ok=True)

    summary = []
    with zipfile.ZipFile(pyz_path, 'r') as z:
        for name in sorted(z.namelist()):
            raw = z.read(name)
            (pyc_dir / name).write_bytes(raw)
            if not name.endswith('.pyc') or len(raw) < 16:
                continue
            magic, bitfield, mtime, src_size = struct.unpack('<4sIII', raw[:16])
            code = marshal.loads(raw[16:])
            buf = io.StringIO()
            _disassemble_recursive(code, buf)
            dis_file = dis_dir / (Path(name).stem + '.dis.txt')
            dis_file.write_text(buf.getvalue(), encoding='utf8')
            summary.append({
                'entry': name,
                'pyc_bytes': len(raw),
                'magic_hex': magic.hex(),
                'bitfield': bitfield,
                'timestamp': mtime,
                'source_size': src_size,
                'top_names': list(code.co_names),
                'disassembly': str(dis_file.relative_to(out_dir)),
            })

    manifest_path = out_dir / 'manifest.json'
    manifest_path.write_text(json.dumps({'pyz': str(pyz_path), 'entries': summary}, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps({'unpacked_to': str(out_dir), 'count': len(summary), 'manifest': str(manifest_path)}, ensure_ascii=False, indent=2))


def cmd_extract_exe(exe_path: Path, out_dir: Path) -> None:
    exe_abs = exe_path.resolve()
    if not exe_abs.exists():
        raise FileNotFoundError(f'找不到安装程序：{exe_abs}')
    out_dir.mkdir(parents=True, exist_ok=True)
    payload_zip = out_dir / 'payload.zip'

    ps_script = r"""
$ErrorActionPreference = 'Stop'
$asm = [System.Reflection.Assembly]::LoadFile($env:XBUD_EXE_PATH)
$stream = $asm.GetManifestResourceStream('payload.zip')
if ($null -eq $stream) { throw '未在程序集内找到嵌入资源 payload.zip。' }
try {
    $fs = [System.IO.File]::Create($env:XBUD_OUT_ZIP)
    try { $stream.CopyTo($fs) } finally { $fs.Dispose() }
} finally {
    $stream.Dispose()
}
"""
    _run_ps(ps_script, {'XBUD_EXE_PATH': str(exe_abs), 'XBUD_OUT_ZIP': str(payload_zip)})

    extracted_dir = out_dir / 'extracted'
    extracted_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(payload_zip, 'r') as z:
        z.extractall(extracted_dir)
        file_count = len(z.infolist())

    print(json.dumps({
        'exe': str(exe_abs),
        'payload_zip': str(payload_zip),
        'extracted_dir': str(extracted_dir),
        'entries': file_count,
    }, ensure_ascii=False, indent=2))


def cmd_encrypt_auth(data_dir: Path, days: int, machine: str | None) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    expires = now + max(1, int(days)) * 86400
    target_machine = machine or os.environ.get('COMPUTERNAME') or socket.gethostname()
    plain = (
        f'machine={target_machine}\n'
        f'issued_utc={now}\n'
        f'expires_utc={expires}\n'
        f'last_seen_utc={now}\n'
    )
    out_file = data_dir / 'auth-state.dat'
    ps_script = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$plainBytes = [System.Text.Encoding]::UTF8.GetBytes($env:XBUD_PLAIN)
$entropy = [System.Text.Encoding]::UTF8.GetBytes($env:XBUD_ENTROPY)
$cipher = [System.Security.Cryptography.ProtectedData]::Protect(
    $plainBytes, $entropy, [System.Security.Cryptography.DataProtectionScope]::CurrentUser
)
[System.IO.File]::WriteAllBytes($env:XBUD_AUTH_FILE, $cipher)
"""
    _run_ps(ps_script, {
        'XBUD_PLAIN': plain,
        'XBUD_ENTROPY': DPAPI_ENTROPY,
        'XBUD_AUTH_FILE': str(out_file.resolve()),
    })
    print(json.dumps({
        'encrypted': str(out_file),
        'machine': target_machine,
        'issued_utc': now,
        'expires_utc': expires,
        'expires_local': datetime.fromtimestamp(expires).isoformat(timespec='seconds'),
        'days': days,
    }, ensure_ascii=False, indent=2))


def cmd_decrypt_auth(auth_file: Path) -> None:
    if not auth_file.exists():
        raise FileNotFoundError(f'找不到授权文件：{auth_file}')
    ps_script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Security
$cipher = [System.IO.File]::ReadAllBytes($env:XBUD_AUTH_FILE)
$entropy = [System.Text.Encoding]::UTF8.GetBytes($env:XBUD_ENTROPY)
$plainBytes = [System.Security.Cryptography.ProtectedData]::Unprotect(
    $cipher, $entropy, [System.Security.Cryptography.DataProtectionScope]::CurrentUser
)
[Console]::Write([System.Text.Encoding]::UTF8.GetString($plainBytes))
"""
    plain = _run_ps(ps_script, {
        'XBUD_AUTH_FILE': str(auth_file.resolve()),
        'XBUD_ENTROPY': DPAPI_ENTROPY,
    })
    fields: dict[str, str] = {}
    for line in plain.splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            fields[k.strip()] = v.strip()

    issued = int(fields.get('issued_utc', '0') or '0')
    expires = int(fields.get('expires_utc', '0') or '0')
    last_seen = int(fields.get('last_seen_utc', '0') or '0')
    now = int(time.time())
    remaining_seconds = max(0, expires - now)
    result = {
        'file': str(auth_file),
        'machine': fields.get('machine', ''),
        'issued_utc': issued,
        'issued_iso': datetime.fromtimestamp(issued, tz=timezone.utc).isoformat() if issued else '',
        'expires_utc': expires,
        'expires_iso': datetime.fromtimestamp(expires, tz=timezone.utc).isoformat() if expires else '',
        'expires_local': datetime.fromtimestamp(expires).isoformat(timespec='seconds') if expires else '',
        'last_seen_utc': last_seen,
        'remaining_seconds': remaining_seconds,
        'expired': now >= expires if expires else True,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _totp_at(secret_bytes: bytes, counter: int, digits: int = 6) -> str:
    digest = hmac.new(secret_bytes, struct.pack('>Q', counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code_int).zfill(digits)


def cmd_totp(secret_json: Path | None, base32_key: str | None) -> None:
    if base32_key:
        norm = base32_key.strip().replace(' ', '').upper()
        pad = (-len(norm)) % 8
        secret_bytes = base64.b32decode(norm + ('=' * pad))
        source = 'cli-base32'
    else:
        target = secret_json or (APP / 'build/totp_secret.json')
        if not target.exists():
            raise FileNotFoundError(f'找不到密钥文件：{target}')
        data = json.loads(target.read_text(encoding='utf8'))
        secret_bytes = bytes.fromhex(data['secret_hex'])
        source = str(target)

    now = int(time.time())
    step = now // 30
    remain = 30 - (now % 30)
    print(json.dumps({
        'source': source,
        'unix_utc': now,
        'seconds_remaining_in_step': remain,
        'prev_code': _totp_at(secret_bytes, step - 1),
        'current_code': _totp_at(secret_bytes, step),
        'next_code': _totp_at(secret_bytes, step + 1),
    }, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description='校园跑助手 v1.3.7 加解密与解包辅助工具')
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_pack = sub.add_parser('pack-pyz', help='将 11 个 Python 模块编译为无源码字节码包 app.pyz')
    p_pack.add_argument('--out', required=True, type=Path)

    p_unpack = sub.add_parser('unpack-pyz', help='解包 app.pyz 并导出 .pyc 与可读字节码反汇编')
    p_unpack.add_argument('--pyz', required=True, type=Path)
    p_unpack.add_argument('--out', required=True, type=Path)

    p_ext = sub.add_parser('extract-exe', help='从单文件安装包 .exe 提取内嵌 payload.zip 并解压')
    p_ext.add_argument('--exe', required=True, type=Path)
    p_ext.add_argument('--out', required=True, type=Path)

    p_enc = sub.add_parser('encrypt-auth', help='使用本机 Windows DPAPI 签发加密授权状态 auth-state.dat')
    p_enc.add_argument('--data', required=True, type=Path)
    p_enc.add_argument('--days', type=int, default=31)
    p_enc.add_argument('--machine', default='')

    p_dec = sub.add_parser('decrypt-auth', help='使用本机 Windows DPAPI 解密查看 auth-state.dat 明文内容')
    p_dec.add_argument('--file', required=True, type=Path)

    p_totp = sub.add_parser('totp', help='计算当前 6 位 TOTP 动态授权码')
    p_totp.add_argument('--secret-json', type=Path, default=None)
    p_totp.add_argument('--base32', default='')

    args = parser.parse_args()
    if args.cmd == 'pack-pyz':
        cmd_pack_pyz(args.out)
    elif args.cmd == 'unpack-pyz':
        cmd_unpack_pyz(args.pyz, args.out)
    elif args.cmd == 'extract-exe':
        cmd_extract_exe(args.exe, args.out)
    elif args.cmd == 'encrypt-auth':
        cmd_encrypt_auth(args.data, args.days, args.machine or None)
    elif args.cmd == 'decrypt-auth':
        cmd_decrypt_auth(args.file)
    elif args.cmd == 'totp':
        cmd_totp(args.secret_json, args.base32 or None)


if __name__ == '__main__':
    main()
