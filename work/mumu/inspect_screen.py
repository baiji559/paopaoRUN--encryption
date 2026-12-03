import argparse, subprocess, time, xml.etree.ElementTree as ET
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('label'); p.add_argument('--tap',nargs=2,type=int); p.add_argument('--no-ui',action='store_true'); a=p.parse_args()
base=[r'E:\AndroidLab\Xiaobudian\MuMu\nx_main\adb.exe','-s','127.0.0.1:16384']
out=Path(__file__).parent/'validation'; out.mkdir(exist_ok=True)
def adb(args, timeout=25):
 return subprocess.run(base+args,capture_output=True,timeout=timeout)
if a.tap:
 r=adb(['shell','input','tap',str(a.tap[0]),str(a.tap[1])]); print('TAP_RESULT',r.returncode)
 time.sleep(0.5)
if not a.no_ui:
 try:
  adb(['shell','rm','-f','/sdcard/xbud-ui.xml'])
  r=adb(['shell','uiautomator','dump','/sdcard/xbud-ui.xml']); print(r.stdout.decode('utf8','replace').strip())
  r=adb(['exec-out','cat','/sdcard/xbud-ui.xml'])
  (out/(a.label+'-ui.xml')).write_bytes(r.stdout)
  for n in ET.fromstring(r.stdout).iter('node'):
   d=n.attrib; t=d.get('text') or d.get('content-desc')
   if t: print(repr(t),d.get('resource-id'),d.get('bounds'),'clickable='+d.get('clickable',''))
 except Exception as e: print('UI_ERROR',type(e).__name__)
r=adb(['exec-out','screencap','-p'])
if r.returncode==0 and r.stdout.startswith(b'\x89PNG'):
 dest=out/(a.label+'-screen.png'); dest.write_bytes(r.stdout); print('SCREENSHOT',dest)
r=adb(['shell','dumpsys','activity','activities'])
for line in r.stdout.decode('utf8','replace').splitlines():
 if 'topResumedActivity' in line: print(line.strip())

