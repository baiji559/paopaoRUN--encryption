"""Package bytecode-only runtime, in-process auth_core, APKs, and Setup.exe for v1.3.7."""
from pathlib import Path
import hashlib
import importlib._bootstrap_external as be
import json
import os
import shutil
import subprocess
import sys
import zipfile
from PIL import Image, ImageDraw, ImageFont

APP_VERSION = '1.3.7'
ROOT = Path(__file__).resolve().parents[2]
APP = Path(__file__).parent
REF_ROOT = Path(r'E:\AndroidLab\Xiaobudian')
RUNTIME_SRC = REF_ROOT / 'Runner/1.3.0/runtime'
CSC = Path(r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe')

STAGE = APP / 'bundle-stage'
RUNTIME = STAGE / 'runtime'
DEPLOY = STAGE / 'app'
ASSETS = DEPLOY / 'assets'


def generate_auth_secret_cs() -> None:
    secret_json = APP / 'build/totp_secret.json'
    if not secret_json.exists():
        raise RuntimeError('未找到 build/totp_secret.json，请先运行 totp_admin_gen.py 生成管理员密钥。')
    data = json.loads(secret_json.read_text(encoding='utf8'))
    raw = bytes.fromhex(data['secret_hex'])
    arr = ', '.join(f'0x{b:02x}' for b in raw)
    cs = (
        'namespace XbudAuth {\n'
        '    internal static class AuthSecret {\n'
        f'        public static readonly byte[] Key = new byte[] {{ {arr} }};\n'
        '    }\n'
        '}\n'
    )
    (APP / 'build/AuthSecret.cs').write_text(cs, encoding='utf8')


def compile_bytecode_archive(out_pyz: Path) -> list[str]:
    secret_json = APP / 'build/totp_secret.json'
    if not secret_json.exists():
        raise RuntimeError('未找到 build/totp_secret.json，请先运行 totp_admin_gen.py 生成管理员密钥。')
    secret_hex = json.loads(secret_json.read_text(encoding='utf8'))['secret_hex']
    modules = [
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
    names = []
    with zipfile.ZipFile(out_pyz, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for mod_name, src_path in modules:
            src = src_path.read_text(encoding='utf8')
            code = compile(src, f'<xbud>/{mod_name}', 'exec', optimize=2)
            pyc_bytes = be._code_to_timestamp_pyc(code, 0, 0)
            z.writestr(f'{mod_name}.pyc', pyc_bytes)
            names.append(f'{mod_name}.pyc')
        secret_src = f'KEY = bytes.fromhex({secret_hex!r})\n'
        secret_code = compile(secret_src, '<xbud>/_auth_secret', 'exec', optimize=2)
        z.writestr('_auth_secret.pyc', be._code_to_timestamp_pyc(secret_code, 0, 0))
        names.append('_auth_secret.pyc')
    return names


def build() -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    for p in (RUNTIME, DEPLOY, ASSETS):
        p.mkdir(parents=True, exist_ok=True)
    (ROOT / 'outputs').mkdir(parents=True, exist_ok=True)
    (ROOT / 'temp').mkdir(parents=True, exist_ok=True)
    (APP / 'build').mkdir(parents=True, exist_ok=True)

    # Copy portable Python 3.12 runtime from existing Runner installation
    if not RUNTIME_SRC.exists():
        raise RuntimeError(f'缺少便携 Python 运行时目录：{RUNTIME_SRC}')
    shutil.copytree(
        RUNTIME_SRC,
        RUNTIME,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '*.pdb', 'test', 'tests'),
    )
    (RUNTIME / 'python312._pth').write_text(
        'python312.zip\n.\nDLLs\nLib/site-packages\n../app/app.pyz\nimport site\n',
        encoding='utf8',
    )

    # Generate AuthSecret.cs for Setup.exe (backend auth runs in-process via auth_core.pyc + _auth_secret.pyc)
    generate_auth_secret_cs()

    # Compile all business Python modules into bytecode-only app.pyz
    pyc_entries = compile_bytecode_archive(DEPLOY / 'app.pyz')

    # Non-Python assets & scripts
    shutil.copy2(APP / 'ocr_worker.ps1', DEPLOY / 'ocr_worker.ps1')
    for source in (APP / 'assets').rglob('*.json'):
        rel_asset = source.relative_to(APP / 'assets')
        if 'evidence' in rel_asset.parts:
            continue
        dest_asset = ASSETS / rel_asset
        dest_asset.parent.mkdir(parents=True, exist_ok=True)
        if rel_asset.as_posix() == 'campus-catalog.json':
            catalog_data = json.loads(source.read_text(encoding='utf8'))
            catalog_data.pop('source_pdf', None)
            dest_asset.write_text(json.dumps(catalog_data, ensure_ascii=False, indent=2), encoding='utf8')
        else:
            shutil.copy2(source, dest_asset)

    runner_apk = ROOT / f'outputs/校园跑助手-v{APP_VERSION}.apk'
    reader_apk = REF_ROOT / 'outputs/MuMu-本地运动读数-v1.1.apk'
    orig_apk = REF_ROOT / 'work/awesome/input/xiaobudian-2.6.8-original.apk'
    for req in (runner_apk, reader_apk, orig_apk):
        if not req.exists():
            raise RuntimeError(f'缺少构建输入文件：{req}')

    shutil.copy2(runner_apk, ASSETS / 'runner.apk')
    shutil.copy2(reader_apk, ASSETS / 'ui-reader.apk')
    if (ASSETS / 'xiaobudian.apk').exists():
        (ASSETS / 'xiaobudian.apk').chmod(0o666)
    shutil.copyfile(orig_apk, ASSETS / 'xiaobudian.apk')

    im = Image.new('RGB', (720, 120), 'white')
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 48)
    draw.text((24, 20), '中文识别环境正常', font=font, fill='black')
    im.save(ASSETS / 'ocr-check.png')

    (DEPLOY / 'uninstall.ps1').write_text(r'''param([string]$DataRoot = '')
$ErrorActionPreference='Stop'
if (-not $DataRoot) {
    $DataRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\data'))
}
$configPath = Join-Path $DataRoot 'connection.json'
if (Test-Path -LiteralPath $configPath) {
    $config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    $headers = @{'X-Xbud-Token'=$config.token}
    try {
        $null = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:38261/stop' -Headers $headers -Body '{}' -ContentType 'application/json' -TimeoutSec 5
        for($i=0; $i -lt 30; $i++) {
            $state = Invoke-RestMethod -Uri 'http://127.0.0.1:38261/state' -Headers $headers -TimeoutSec 5
            if($state.phase -notin @('checking','preparing','running','finishing')){break}
            Start-Sleep -Seconds 1
        }
        if($state.phase -in @('preparing','running','finishing')){throw '请先在 MuMu 中暂停任务，再移除后台。'}
    } catch [System.Net.WebException] {}
}
Unregister-ScheduledTask -TaskName 'XbudRunnerBridge' -Confirm:$false -ErrorAction SilentlyContinue
$pidFile = Join-Path $DataRoot 'bridge.pid'
if(Test-Path -LiteralPath $pidFile){
    $bridgePid = [int](Get-Content -LiteralPath $pidFile -Raw)
    $process = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $bridgePid) -ErrorAction SilentlyContinue
    if($process -and $process.CommandLine -like '*bridge_server*'){Stop-Process -Id $bridgePid}
}
Write-Output '后台已停止，登录启动已取消。可自行删除 Runner 目录；MuMu 和小步点数据会保留。'
''', encoding='utf-8-sig')

    # Verify zero .py files and zero unsigned .exe files in DEPLOY (app/)
    app_py_files = [str(p.relative_to(STAGE)) for p in DEPLOY.rglob('*.py')]
    if app_py_files:
        raise RuntimeError(f'app 目录仍包含明文 .py 文件：{app_py_files}')
    app_exe_files = [str(p.relative_to(STAGE)) for p in DEPLOY.rglob('*.exe')]
    if app_exe_files:
        raise RuntimeError(f'app 目录仍包含未签名 .exe 文件：{app_exe_files}')

    payload = APP / 'build/payload.zip'
    with zipfile.ZipFile(payload, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in STAGE.rglob('*'):
            if p.is_file():
                z.write(p, p.relative_to(STAGE).as_posix())

    dest = ROOT / f'outputs/校园跑助手-一键部署-v{APP_VERSION}.exe'
    os.environ['TEMP'] = os.environ['TMP'] = str(ROOT / 'temp')
    cmd = [
        str(CSC),
        '/nologo',
        '/codepage:65001',
        '/target:winexe',
        '/platform:x64',
        '/optimize+',
        f'/out:{dest}',
        f'/resource:{payload},payload.zip',
        '/reference:System.Windows.Forms.dll',
        '/reference:System.Drawing.dll',
        '/reference:System.IO.Compression.dll',
        '/reference:System.IO.Compression.FileSystem.dll',
        '/reference:System.Security.dll',
        '/reference:System.Web.Extensions.dll',
        str(APP / 'Setup.cs'),
        str(APP / 'AuthCore.cs'),
        str(APP / 'build/AuthSecret.cs'),
    ]
    p = subprocess.run(cmd, capture_output=True)
    (APP / 'build/setup-compile.log').write_bytes(p.stdout + p.stderr)
    if p.returncode:
        raise RuntimeError(p.stdout.decode('utf8', 'replace') + p.stderr.decode('utf8', 'replace'))

    usage_path = ROOT / f'outputs/使用说明-v{APP_VERSION}.txt'
    usage_path.write_text(f"""校园跑助手 v{APP_VERSION}（分享部署版）使用说明
======================================

北校区适配说明：五个点位已通过原版准备地图独立复核，跑道环线已接入。在应用首页选择“上海现代化工职业学院 · 北校区”。规则为至少2公里、配速3′30″–10′00″/公里、步频50–300步/分钟；自动结束目标预留至2.10公里。南校区未加入，嘉定校区可单独选择。尚未进行实际跑步或提交成绩，最终有效性以小步点确认为准。

1. 运行环境要求
   - Windows 10 / 11（64 位）
   - 已安装 MuMu 模拟器 12（脚本会自动检测安装位置，也可在安装器界面手动浏览选择）
   - 需要提前联系管理员获取 6 位授权验证码

2. 一键部署步骤
   - 将「校园跑助手-一键部署-v{APP_VERSION}.exe」发给需要安装的电脑并双击运行。
   - 程序会自动识别可用安装盘与 MuMu 模拟器目录。
   - 输入当前 6 位动态验证码，点击「验证并一键部署」。
   - 部署完成后会在 MuMu 内自动安装并打开「校园跑助手」。

3. 每 31 天动态码续期说明
   - 每次验证通过后，本机获得 31 天（744 小时）使用权限。
   - 满 31 天后应用会自动锁定，在 MuMu 内「校园跑助手」主界面点击「输入动态码解锁」即可输入新 6 位动态码继续使用下一个 31 天周期。
   - 也可在「校园跑助手」右上角设置菜单随时续期，或重新运行一键部署程序。
""", encoding='utf8')

    manifest = {
        'version': APP_VERSION,
        'apk': {'path': str(runner_apk), 'sha256': hashlib.sha256(runner_apk.read_bytes()).hexdigest()},
        'installer': {
            'path': str(dest),
            'sha256': hashlib.sha256(dest.read_bytes()).hexdigest(),
            'bytes': dest.stat().st_size,
        },
        'bytecode_archive_entries': pyc_entries,
        'app_plaintext_py_count': len(app_py_files),
        'app_unsigned_exe_count': len(app_exe_files),
        'auth_lease_days': 31,
        'includes_python_numpy_pillow': True,
        'mumu_auto_detect': True,
        'windows_chinese_ocr_required': True,
    }
    (ROOT / f'outputs/校园跑助手-v{APP_VERSION}-manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf8'
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    build()
