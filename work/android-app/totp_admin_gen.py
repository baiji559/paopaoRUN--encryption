"""Generate TOTP secret, build-time JSON, and scannable Microsoft Authenticator QR code."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import time
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
BUILD_DIR = Path(__file__).resolve().parent / 'build'
OUT_DIR = ROOT / 'outputs' / '管理员密钥-请勿分享'

# QR Code Level M tables for Versions 1..10:
# (total_codewords, [(num_blocks, data_cw_per_block, ecc_cw_per_block), ...], alignment_centers)
QR_M_SPECS = {
    1: (26, [(1, 16, 10)], []),
    2: (44, [(1, 28, 16)], [6, 18]),
    3: (70, [(1, 44, 26)], [6, 22]),
    4: (100, [(2, 32, 18)], [6, 26]),
    5: (134, [(2, 43, 24)], [6, 30]),
    6: (172, [(4, 27, 16)], [6, 34]),
    7: (196, [(4, 31, 18)], [6, 22, 38]),
    8: (242, [(2, 38, 22), (2, 39, 22)], [6, 24, 42]),
    9: (292, [(3, 36, 22), (2, 37, 22)], [6, 26, 46]),
    10: (346, [(4, 43, 26), (1, 44, 26)], [6, 28, 50]),
}


def _gf_init():
    exp = [0] * 512
    log = [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


_GF_EXP, _GF_LOG = _gf_init()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_gen_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        # Multiply poly by (x + alpha^i) in GF(2^8)
        nxt = [0] * (len(poly) + 1)
        root = _GF_EXP[i]
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_encode(data: list[int], ecc_len: int) -> list[int]:
    gen = _rs_gen_poly(ecc_len)
    res = list(data) + [0] * ecc_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _encode_bits(payload: bytes) -> tuple[int, list[int]]:
    chosen_ver = None
    for ver in range(1, 11):
        _, blocks, _ = QR_M_SPECS[ver]
        data_cw = sum(n * d for n, d, _ in blocks)
        count_bits = 8 if ver <= 9 else 16
        needed_bits = 4 + count_bits + len(payload) * 8
        if needed_bits <= data_cw * 8:
            chosen_ver = ver
            break
    if chosen_ver is None:
        raise ValueError('Payload too long for QR versions 1..10')

    _, blocks, _ = QR_M_SPECS[chosen_ver]
    data_cw = sum(n * d for n, d, _ in blocks)
    count_bits = 8 if chosen_ver <= 9 else 16

    bits: list[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(payload), count_bits)
    for b in payload:
        push(b, 8)

    cap_bits = data_cw * 8
    terminator = min(4, cap_bits - len(bits))
    bits.extend([0] * terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    pad_bytes = [0xEC, 0x11]
    idx = 0
    while len(bits) < cap_bits:
        push(pad_bytes[idx % 2], 8)
        idx += 1

    raw_cw = []
    for i in range(0, len(bits), 8):
        v = 0
        for j in range(8):
            v = (v << 1) | bits[i + j]
        raw_cw.append(v)

    data_blocks = []
    ecc_blocks = []
    offset = 0
    for num_b, d_len, e_len in blocks:
        for _ in range(num_b):
            blk = raw_cw[offset:offset + d_len]
            offset += d_len
            data_blocks.append(blk)
            ecc_blocks.append(_rs_encode(blk, e_len))

    interleaved = []
    max_d = max(len(b) for b in data_blocks)
    for i in range(max_d):
        for b in data_blocks:
            if i < len(b):
                interleaved.append(b[i])
    max_e = max(len(b) for b in ecc_blocks)
    for i in range(max_e):
        for b in ecc_blocks:
            if i < len(b):
                interleaved.append(b[i])

    out_bits = []
    for cw in interleaved:
        for s in range(7, -1, -1):
            out_bits.append((cw >> s) & 1)
    # Remainder bits for Versions 2..6 = 7, Versions 7..10 = 0
    if 2 <= chosen_ver <= 6:
        out_bits.extend([0] * 7)
    return chosen_ver, out_bits


def _format_bits(mask: int) -> int:
    # ECC level M -> 00
    data = (0b00 << 3) | mask
    rem = data << 10
    gen = 0b10100110111
    for i in range(4, -1, -1):
        if (rem >> (i + 10)) & 1:
            rem ^= gen << i
    raw = (data << 10) | rem
    return raw ^ 0b101010000010010


def _version_bits(ver: int) -> int:
    rem = ver << 12
    gen = 0b1111100100101
    for i in range(5, -1, -1):
        if (rem >> (i + 12)) & 1:
            rem ^= gen << i
    return (ver << 12) | rem


def _penalty(mat: list[list[int]]) -> int:
    n = len(mat)
    score = 0
    # Rule 1: runs of 5+
    for r in range(n):
        run_c = mat[r][0]
        run_l = 1
        for c in range(1, n):
            if mat[r][c] == run_c:
                run_l += 1
            else:
                if run_l >= 5:
                    score += 3 + (run_l - 5)
                run_c = mat[r][c]
                run_l = 1
        if run_l >= 5:
            score += 3 + (run_l - 5)
    for c in range(n):
        run_c = mat[0][c]
        run_l = 1
        for r in range(1, n):
            if mat[r][c] == run_c:
                run_l += 1
            else:
                if run_l >= 5:
                    score += 3 + (run_l - 5)
                run_c = mat[r][c]
                run_l = 1
        if run_l >= 5:
            score += 3 + (run_l - 5)
    # Rule 2: 2x2 blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = mat[r][c]
            if v == mat[r][c + 1] == mat[r + 1][c] == mat[r + 1][c + 1]:
                score += 3
    # Rule 3: 1:1:3:1:1 patterns
    pat1 = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    pat2 = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for r in range(n):
        row = mat[r]
        for c in range(n - 10):
            seg = row[c:c + 11]
            if seg == pat1 or seg == pat2:
                score += 40
    for c in range(n):
        col = [mat[r][c] for r in range(n)]
        for r in range(n - 10):
            seg = col[r:r + 11]
            if seg == pat1 or seg == pat2:
                score += 40
    # Rule 4: dark ratio
    dark = sum(sum(row) for row in mat)
    pct = (dark * 100) // (n * n)
    prev5 = abs(pct - pct % 5 - 50) // 5
    next5 = abs(pct - pct % 5 + 5 - 50) // 5
    score += min(prev5, next5) * 10
    return score


def make_qr_matrix(text: str) -> list[list[int]]:
    ver, bits = _encode_bits(text.encode('utf-8'))
    size = 17 + 4 * ver
    grid = [[-1] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def set_fn(r: int, c: int, val: int) -> None:
        grid[r][c] = val
        func[r][c] = True

    def place_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    if dr in (-1, 7) or dc in (-1, 7):
                        set_fn(r, c, 0)
                    elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                        set_fn(r, c, 1)
                    else:
                        set_fn(r, c, 0)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Alignment patterns
    centers = QR_M_SPECS[ver][2]
    for cr in centers:
        for cc in centers:
            if func[cr][cc]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    set_fn(cr + dr, cc + dc, val)

    # Timing patterns
    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        if not func[6][i]:
            set_fn(6, i, val)
        if not func[i][6]:
            set_fn(i, 6, val)

    # Dark module
    set_fn(size - 8, 8, 1)

    # Reserve format info areas
    for i in range(9):
        if i != 6:
            set_fn(8, i, 0)
            set_fn(i, 8, 0)
    for i in range(8):
        set_fn(8, size - 1 - i, 0)
    for i in range(7):
        set_fn(size - 1 - i, 8, 0)

    # Version info for ver >= 7
    if ver >= 7:
        vbits = _version_bits(ver)
        for i in range(18):
            b = (vbits >> i) & 1
            a = size - 11 + (i % 3)
            c = i // 3
            set_fn(c, a, b)
            set_fn(a, c, b)

    # Data placement
    bit_idx = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not func[r][c]:
                    grid[r][c] = bits[bit_idx] if bit_idx < len(bits) else 0
                    bit_idx += 1
        up = not up
        col -= 2

    mask_fns = [
        lambda r, c: (r + c) % 2 == 0,
        lambda r, c: r % 2 == 0,
        lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0,
        lambda r, c: (r // 2 + c // 3) % 2 == 0,
        lambda r, c: ((r * c) % 2 + (r * c) % 3) == 0,
        lambda r, c: (((r * c) % 2) + ((r * c) % 3)) % 2 == 0,
        lambda r, c: (((r + c) % 2) + ((r * c) % 3)) % 2 == 0,
    ]

    best_mat = None
    best_score = 10**9
    for m_id, m_fn in enumerate(mask_fns):
        cand = [row[:] for row in grid]
        for r in range(size):
            for c in range(size):
                if not func[r][c] and m_fn(r, c):
                    cand[r][c] ^= 1
        fb = _format_bits(m_id)
        # Place 15 format bits: bit 14 (MSB) at (8,0)/(size-1,8) down to bit 0 (LSB) at (0,8)/(8,size-1)
        tl_coords = [
            (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
            (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
        ]
        br_coords = [
            (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
            (size - 5, 8), (size - 6, 8), (size - 7, 8),
            (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
            (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
        ]
        for idx in range(15):
            b = (fb >> (14 - idx)) & 1
            r1, c1 = tl_coords[idx]
            r2, c2 = br_coords[idx]
            cand[r1][c1] = b
            cand[r2][c2] = b
        sc = _penalty(cand)
        if sc < best_score:
            best_score = sc
            best_mat = cand

    return best_mat


def render_qr_png(matrix: list[list[int]], out_path: Path, box_size: int = 12, border: int = 4) -> None:
    n = len(matrix)
    dim = (n + border * 2) * box_size
    im = Image.new('RGB', (dim, dim), 'white')
    draw = ImageDraw.Draw(im)
    for r in range(n):
        for c in range(n):
            if matrix[r][c]:
                x0 = (c + border) * box_size
                y0 = (r + border) * box_size
                draw.rectangle([x0, y0, x0 + box_size - 1, y0 + box_size - 1], fill='black')
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path)


def totp_code(secret_bytes: bytes, ts: int | None = None, step: int = 30, digits: int = 6) -> str:
    if ts is None:
        ts = int(time.time())
    counter = ts // step
    digest = hmac.new(secret_bytes, struct.pack('>Q', counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code_int).zfill(digits)


def main() -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    secret_file = BUILD_DIR / 'totp_secret.json'
    if secret_file.exists():
        data = json.loads(secret_file.read_text(encoding='utf-8'))
        secret_bytes = bytes.fromhex(data['secret_hex'])
        secret_b32 = data['secret_base32']
    else:
        secret_bytes = secrets.token_bytes(20)
        secret_b32 = base64.b32encode(secret_bytes).decode('ascii').rstrip('=')
        data = {
            'secret_hex': secret_bytes.hex(),
            'secret_base32': secret_b32,
            'issuer': 'CampusRunner',
            'account': 'Auth',
            'digits': 6,
            'period': 30,
            'algorithm': 'SHA1',
            'lease_days': 31,
        }
        secret_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

    uri = (
        f"otpauth://totp/{data['issuer']}:{data['account']}"
        f"?secret={secret_b32}&issuer={data['issuer']}&algorithm=SHA1&digits=6&period=30"
    )
    qr_path = OUT_DIR / 'Microsoft-Authenticator-绑定二维码.png'
    mat = make_qr_matrix(uri)
    render_qr_png(mat, qr_path, box_size=12, border=4)

    note_path = OUT_DIR / '管理员密钥说明.txt'
    note_text = f"""校园跑助手 v1.3.1 — Microsoft Authenticator 管理员密钥说明（请勿分享给他人）
========================================================================

1. 绑定方式（二选一）：
   方式 A（推荐）：打开手机上的 Microsoft Authenticator App -> 点击右上角「+」-> 选择「其他账户」-> 扫描同目录下的图片：
   Microsoft-Authenticator-绑定二维码.png

   方式 B（手动输入）：在 Microsoft Authenticator 选择「手动输入代码」：
   - 账户名：CampusRunner:Auth
   - 密钥（Secret Key）：{secret_b32}
   - 算法：SHA1 / 6位数字 / 30秒刷新（默认）

2. 授权机制说明：
   - 本密钥与您分享出去的「校园跑助手-一键部署-v1.3.1.exe」绑定。
   - 分享的安装包内不包含二维码和明文密钥说明，也不包含任何 Python 明文源码。
   - 用户首次安装时需要向您获取 Microsoft Authenticator 当前显示的 6 位动态验证码完成激活。
   - 每次验证通过后，可在该电脑上正常使用 31 天（744 小时）。
   - 满 31 天后应用会自动进入锁定状态，用户需再次输入您提供的最新 6 位动态验证码解锁，解锁后继续获得下一个 31 天使用周期。

3. 安全提醒：
   - 请妥善保管本文件夹内的二维码与密钥，切勿连同安装包一起发送给其他用户。
   - 请确保电脑系统时间准确（与网络时间同步），否则 TOTP 校验会因时间偏差而失败。
"""
    note_path.write_text(note_text, encoding='utf-8')
    print(json.dumps({
        'qr_path': str(qr_path),
        'note_path': str(note_path),
        'secret_file': str(secret_file),
        'qr_size': f'{len(mat)}x{len(mat)}',
        'current_sample_code': totp_code(secret_bytes),
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
