"""Local MuMu/ADB bridge. No account API, Root, or network access."""
from pathlib import Path
import io
import json
import math
import os
import re
import subprocess
import time
import threading
from PIL import Image

def _default_root():
    p = Path(__file__).resolve()
    for parent in p.parents:
        if parent.suffix == '.pyz':
            return parent.parents[3]
    return p.parents[2]


ROOT = Path(os.environ.get('XBUD_TASK_ROOT', str(_default_root())))
LAB = Path(os.environ.get('XBUD_LAB_DIR', str(Path(__file__).resolve().parent)))
os.environ['TEMP'] = os.environ['TMP'] = str(ROOT / 'temp')

def gcj02(lon, lat):
    if not (72.004 <= lon <= 137.8347 and .8293 <= lat <= 55.8271):
        return lon, lat
    pi = math.pi; x = lon - 105.; y = lat - 35.
    dlat = -100+2*x+3*y+.2*y*y+.1*x*y+.2*math.sqrt(abs(x))
    dlat += (20*math.sin(6*x*pi)+20*math.sin(2*x*pi))*2/3
    dlat += (20*math.sin(y*pi)+40*math.sin(y*pi/3))*2/3
    dlat += (160*math.sin(y*pi/12)+320*math.sin(y*pi/30))*2/3
    dlon = 300+x+2*y+.1*x*x+.1*x*y+.1*math.sqrt(abs(x))
    dlon += (20*math.sin(6*x*pi)+20*math.sin(2*x*pi))*2/3
    dlon += (20*math.sin(x*pi)+40*math.sin(x*pi/3))*2/3
    dlon += (150*math.sin(x*pi/12)+300*math.sin(x*pi/30))*2/3
    rad = math.radians(lat); magic = 1-.006693421622965943*math.sin(rad)**2
    sq = math.sqrt(magic)
    return (lon+dlon*180/(6378245/sq*math.cos(rad)*pi),
            lat+dlat*180/((6378245*(1-.006693421622965943))/(magic*sq)*pi))

def mumu_bd09(point):
    lon, lat = gcj02(point['longitude'], point['latitude'])
    xp = math.pi*3000/180
    z = math.hypot(lon, lat)+.00002*math.sin(lat*xp)
    theta = math.atan2(lat, lon)+.000003*math.cos(lon*xp)
    return {'longitude': z*math.cos(theta)+.0065, 'latitude': z*math.sin(theta)+.006}

def distance(a, b):
    r = 6371008.8
    dlat = math.radians(b['latitude']-a['latitude'])
    dlon = math.radians(b['longitude']-a['longitude'])
    h = math.sin(dlat/2)**2+math.cos(math.radians(a['latitude']))*math.cos(math.radians(b['latitude']))*math.sin(dlon/2)**2
    return 2*r*math.asin(math.sqrt(min(1., h)))

def checked_point(p):
    lon, lat = float(p['longitude']), float(p['latitude'])
    if not math.isfinite(lon) or not math.isfinite(lat) or not -180<=lon<=180 or not -85<=lat<=85:
        raise ValueError('Invalid longitude/latitude.')
    return {'longitude':lon, 'latitude':lat}

def _parse_mumu_instances(raw_text):
    try:
        data = json.loads((raw_text or '').lstrip('\ufeff').strip() or '{}')
    except Exception:
        return []
    entries = []
    if isinstance(data, dict):
        if 'index' in data or 'is_android_started' in data:
            entries = [data]
        else:
            entries = [v for v in data.values() if isinstance(v, dict)]
    elif isinstance(data, list):
        entries = [v for v in data if isinstance(v, dict)]

    parsed = []
    for item in entries:
        try:
            idx = int(str(item.get('index', 0)))
        except (TypeError, ValueError):
            continue
        host = str(item.get('adb_host_ip') or '127.0.0.1').strip() or '127.0.0.1'
        try:
            port = int(item.get('adb_port') or 0)
        except (TypeError, ValueError):
            port = 0
        serial = f'{host}:{port}' if port > 0 else f'127.0.0.1:{16384 + 32 * idx}'
        parsed.append({
            'vm': idx,
            'serial': serial,
            'android_started': bool(item.get('is_android_started')),
            'process_started': bool(item.get('is_process_started')),
        })
    parsed.sort(key=lambda x: (not x['android_started'], not x['process_started'], x['vm']))
    return parsed


class MuMu:
    def __init__(self, vm=0, serial='127.0.0.1:16384', mumu_root=None):
        self.vm=vm; self.serial=serial
        base = Path(mumu_root or os.environ.get('XBUD_MUMU_ROOT') or str(ROOT / 'MuMu'))
        self.mumu_root = base
        nx_adb = base / 'nx_main/adb.exe'
        shell_adb = base / 'shell/adb.exe'
        self.adb_exe = nx_adb if nx_adb.exists() or not shell_adb.exists() else shell_adb
        self.cli_exe = base / 'nx_main/mumu-cli.exe'
        self.cli_lock=threading.Lock()

    def _run(self, args, timeout=15):
        p = subprocess.run([str(x) for x in args], capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if p.returncode:
            raise RuntimeError(f'Command failed ({p.returncode}): {p.stderr.decode("utf8","replace")[-500:]}')
        return p.stdout

    def adb(self, *args, timeout=15):
        return self._run([self.adb_exe,'-s',self.serial,*args], timeout)

    def _mumu_instances(self):
        if not self.cli_exe.exists():
            return []
        try:
            raw = self._run([self.cli_exe, 'info', '-v', 'all'], timeout=5).decode('utf-8-sig', 'replace')
            return _parse_mumu_instances(raw)
        except BaseException:
            return []

    def _adb_devices(self):
        devices = {}
        try:
            txt = self._run([self.adb_exe, 'devices'], timeout=5).decode('utf8', 'replace')
        except BaseException:
            return devices
        for line in txt.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0].lower() != 'list':
                devices[parts[0]] = parts[1].lower()
        return devices

    def _is_online(self, serial):
        try:
            if serial == self.serial:
                return self.adb('get-state', timeout=3).strip() == b'device'
            return self._run([self.adb_exe, '-s', serial, 'get-state'], timeout=3).strip() == b'device'
        except BaseException:
            return False

    def _connect_serial(self, serial, devices=None):
        if devices and devices.get(serial) == 'offline':
            try:
                self._run([self.adb_exe, 'disconnect', serial], timeout=4)
            except BaseException:
                pass
            time.sleep(0.25)
        try:
            self._run([self.adb_exe, 'connect', serial], timeout=4)
        except BaseException:
            pass
        time.sleep(0.3)
        return self._is_online(serial)

    def ensure_connected(self, auto_launch=False, timeout=15):
        if self._is_online(self.serial):
            return self.serial

        def gather_candidates(devices):
            instances = self._mumu_instances()
            candidates = []
            seen = set()
            def add(vm, serial):
                if serial and serial not in seen:
                    seen.add(serial)
                    candidates.append((vm, serial))
            for item in instances:
                if item['android_started'] or item['process_started']:
                    add(item['vm'], item['serial'])
            add(self.vm, self.serial)
            for ser, st in devices.items():
                if st == 'device':
                    vm_guess = self.vm
                    m = re.match(r'^127\.0\.0\.1:(\d+)$', ser)
                    if m:
                        port = int(m.group(1))
                        if port >= 16384 and (port - 16384) % 32 == 0:
                            vm_guess = (port - 16384) // 32
                    add(vm_guess, ser)
            for item in instances:
                add(item['vm'], item['serial'])
            return candidates

        devices = self._adb_devices()
        candidates = gather_candidates(devices)
        for vm, ser in candidates:
            if self._connect_serial(ser, devices):
                self.vm = vm
                self.serial = ser
                return self.serial

        # Stale ADB daemon / offline recovery: reset adb server and retry candidates once
        try:
            self._run([self.adb_exe, 'kill-server'], timeout=5)
        except BaseException:
            pass
        time.sleep(0.4)
        try:
            self._run([self.adb_exe, 'start-server'], timeout=8)
        except BaseException:
            pass
        time.sleep(0.6)
        devices = self._adb_devices()
        for vm, ser in candidates:
            if self._connect_serial(ser, devices):
                self.vm = vm
                self.serial = ser
                return self.serial

        if auto_launch and self.cli_exe.exists():
            try:
                self._run([self.cli_exe, 'control', '--vmindex', str(self.vm), 'launch'], timeout=15)
            except BaseException:
                pass
            deadline = time.monotonic() + max(1, timeout)
            while time.monotonic() < deadline:
                devices = self._adb_devices()
                for vm, ser in gather_candidates(devices):
                    if self._connect_serial(ser, devices):
                        self.vm = vm
                        self.serial = ser
                        return self.serial
                time.sleep(1.0)

        devices = self._adb_devices()
        state = devices.get(self.serial, 'not found')
        raise RuntimeError(f'未连接到 MuMu 模拟器（目标 {self.serial}，状态：{state}）。请确认 MuMu 模拟器已完全启动进入桌面后再重试。')

    def cli(self, *args):
        with self.cli_lock:
            result=json.loads(self._run([self.cli_exe,'control','--vmindex',self.vm,'tool',*args]).decode('utf-8-sig'))
        if result.get('errcode') != 0: raise RuntimeError('MuMu rejected command: '+str(result))
        return result

    def location(self, point):
        point=checked_point(point); native=mumu_bd09(point)
        self.cli('location','--longitude',f'{native["longitude"]:.7f}','--latitude',f'{native["latitude"]:.7f}')

    def shake(self): self.cli('func','--name','shake')

    def activity(self):
        for attempt in range(3):
            txt=self.adb('shell','dumpsys','activity','activities').decode('utf8','replace')
            for key in ('topResumedActivity=', 'mResumedActivity:', 'ResumedActivity:'):
                for line in txt.splitlines():
                    if key in line:
                        match=re.search(r'\bu\d+\s+(\S+)',line)
                        if match:return match.group(1)
            if attempt<2:time.sleep(.3)
        raise RuntimeError('Cannot determine foreground activity after three checks.')

    def require_preparation(self):
        a=self.activity()
        if a != 'run.xbud.android/.mvp.ui.sport.run.RunStartActivity':
            raise RuntimeError('Open the running preparation map first. Current activity: '+a)

    def gps(self):
        # Keep only the GPS fix, never write the full device/location dump.
        txt=self.adb('shell','dumpsys','location').decode('utf8','replace')
        m=re.search(r'last location=Location\[gps\s+(-?[\d.]+),(-?[\d.]+)',txt)
        if not m:raise RuntimeError('No GPS fix available.')
        return checked_point({'latitude':m[1],'longitude':m[2]})

    def wait_gps(self, target, timeout=15):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            fix=self.gps()
            if distance(fix,target)<3:return fix
            time.sleep(.4)
        raise RuntimeError('GPS did not reach the requested position within 15 seconds.')

    def screen_size(self):
        try:
            disp=self.adb('shell','dumpsys','window','displays').decode('utf8','replace')
            cur=re.search(r'\bcur=(\d+)x(\d+)',disp)
            if cur:return (int(cur.group(1)),int(cur.group(2)))
        except BaseException:pass
        txt=self.adb('shell','wm','size').decode('utf8','replace')
        override=re.search(r'Override size:\s*(\d+)\s*x\s*(\d+)',txt)
        physical=re.search(r'Physical size:\s*(\d+)\s*x\s*(\d+)',txt)
        m=override or physical or re.search(r'(\d+)\s*x\s*(\d+)',txt)
        return (int(m.group(1)),int(m.group(2))) if m else (900,1600)

    def grant_permissions(self,package,permissions):
        for perm in permissions:
            try:self.adb('shell','pm','grant',package,perm)
            except BaseException:pass

    def screenshot(self, path=None):
        raw=self.adb('exec-out','screencap','-p')
        if not raw.startswith(b'\x89PNG'):raise RuntimeError('Invalid screenshot response.')
        img=Image.open(io.BytesIO(raw));img.load()
        if path is not None:Path(path).write_bytes(raw)
        return img

    def read_ui(self,full=False):
        txt=self.adb('shell','am','instrument','-w','-e','seconds','1','-e','full','true' if full else 'false','local.xbud.uireader/.Reader',timeout=20).decode('utf8','replace')
        for line in txt.splitlines():
            if line.startswith('INSTRUMENTATION_STATUS: snapshot='):
                return json.loads(line.partition('snapshot=')[2])
        raise RuntimeError('UI reader returned no snapshot. Install the bundled reader APK first.')

    def zoom_out(self, require_prep=True, delay=1.5):
        if require_prep:
            self.require_preparation()
        self.adb('shell','am','instrument','-w','-e','action','zoom-out','local.xbud.uireader/.Reader',timeout=20)
        if delay:
            time.sleep(delay)

    def capture_settled(self,path,delay=3):
        time.sleep(delay)
        return self.screenshot(path)

def save_json(path,data):
    Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
