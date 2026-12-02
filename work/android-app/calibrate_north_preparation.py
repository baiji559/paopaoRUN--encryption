"""Calibrate configured northern-campus targets in preparation only; never presses Start."""
import argparse,json,os,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
APP=Path(__file__).parent
sys.path[:0]=[str(APP),str(ROOT/'work/mumu')]
os.environ.update(XBUD_TASK_ROOT=r'E:\AndroidLab\Xiaobudian',XBUD_LAB_DIR=str(ROOT/'temp/core-data'))
from mumu_bridge import MuMu
from campus_vision import offset_point
from vision_runner import OCR,read_checkpoint
from checkpoint_calibration import calibrate
from campus_profiles import load_profile
PREP='run.xbud.android/.mvp.ui.sport.run.RunStartActivity'
HOME='run.xbud.android/.mvp.ui.other.MainActivity'
def click(m,ui,key):
 for n in ui.get('nodes',[]):
  if n.get('id')==key and len(n.get('bounds') or ())==4:
   l,t,r,b=n['bounds']
   if r>l and b>t:m.adb('shell','input','tap',str((l+r)//2),str((t+b)//2));return True
 return False

def main():
 parser=argparse.ArgumentParser()
 parser.add_argument('--candidates',type=Path,required=True)
 parser.add_argument('--output',type=Path,required=True)
 args=parser.parse_args()
 points=json.loads(args.candidates.read_text(encoding='utf8'))
 args.output.mkdir(parents=True,exist_ok=True)
 m=MuMu();profile=load_profile(APP,'shmcvc-north');original=m.gps();ocr=OCR(APP/'ocr_worker.ps1')
 try:
  for index,name in enumerate(['田径场旗杆处','田径场司令台','田径场锤炼意志','田径场5号点']):
   folder=args.output/str(index);folder.mkdir(exist_ok=True)
   if (folder/'proof.json').exists():continue
   # Close only the explicit ad close control; do not click ad content.
   ui=m.read_ui(True)
   if click(m,ui,'beizi_interstitial_ad_close_container_rl'):time.sleep(.8)
   activity=m.activity()
   if activity not in (HOME,PREP):raise RuntimeError('Unexpected page: '+activity)
   if 'RunAdvancedActivity' in m.adb('shell','dumpsys','activity','activities').decode('utf8','replace'):raise RuntimeError('Existing exercise; abort')
   if activity==PREP:
    p=offset_point(points[name],-12,-8);m.location(p);m.wait_gps(p)
    m.adb('shell','input','keyevent','4')
   else:
    p=offset_point(points[name],-12,-8);m.location(p);m.wait_gps(p)
   entered=False
   for _ in range(10):
    time.sleep(.7);ui=m.read_ui(True)
    if click(m,ui,'beizi_interstitial_ad_close_container_rl'):continue
    if m.activity()==HOME and click(m,ui,'btnMiddle'):entered=True;break
   if not entered:raise RuntimeError('Preparation entry unavailable; no coordinate taps')
   time.sleep(1);m.require_preparation();click(m,m.read_ui(True),'tvScore');time.sleep(2)
   m.zoom_out(require_prep=True,delay=1.2)
   read=read_checkpoint(m.screenshot(folder/'before.png'),ocr,profile,folder)
   print(json.dumps({'wanted':name,'observed':read.get('observed_name'),'text':read.get('ocr_text')},ensure_ascii=False),flush=True)
   if read.get('observed_name')!=name:
    (folder/'not-matched.json').write_text(json.dumps(read,ensure_ascii=False,indent=2),encoding='utf8');continue
   try:
    # Keep every sample comfortably inside the same auto-fit map range.
    far=offset_point(points[name],-130,-40);m.location(far);m.wait_gps(far);time.sleep(3)
    proof=calibrate(m,name,profile,ocr,folder/'samples',m.require_preparation,time.sleep,lambda:None,preparation=True)
    (folder/'proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'verified':name,'coordinate':proof['coordinate'],'independent_error_m':proof['independent_error_m']},ensure_ascii=False),flush=True)
   except Exception as error:
    print(json.dumps({'not_verified':name,'reason':str(error)},ensure_ascii=False),flush=True)
 finally:
  ocr.close()
  if m.activity() in (HOME,PREP):m.location(original);m.wait_gps(original)
  print('No exercise started; original GPS restored while in home/preparation context',flush=True)
if __name__=='__main__':main()
