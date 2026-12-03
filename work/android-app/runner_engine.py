"""Automatic local workflow; campus recognition is bounded to reviewed points."""
import json,math,re,threading,time
from pathlib import Path
from datetime import datetime
from mumu_bridge import MuMu,ROOT,LAB,distance,save_json
from campus_routes import RoadGraph
from campus_controller import interpolate
from vision_runner import OCR,read_checkpoint,recover_viewport
from checkpoint_calibration import load_points,graph_for,calibrate,store_point
from campus_profiles import load_profile, require_route, matches_record

HOME='run.xbud.android/.mvp.ui.other.MainActivity'
PREP='run.xbud.android/.mvp.ui.sport.run.RunStartActivity'
ACTIVE='run.xbud.android/.mvp.ui.sport.run.RunAdvancedActivity'
RUN_PERMISSIONS=(
 'android.permission.ACCESS_FINE_LOCATION',
 'android.permission.ACCESS_COARSE_LOCATION',
 'android.permission.ACCESS_BACKGROUND_LOCATION',
 'android.permission.ACTIVITY_RECOGNITION',
 'android.permission.POST_NOTIFICATIONS',
 'android.permission.READ_PHONE_STATE',
)

def metrics(ui):
 values={n.get('id'):n.get('text','') for n in ui.get('nodes',[]) if n.get('id') in ('tvDistance','tvTime','tvSpeed','tvStep')}
 try:
  pace=[int(s) for s in re.findall(r'\d+',values['tvSpeed'])]
  return {'distance_km':float(values['tvDistance']),'elapsed':values['tvTime'],
          'pace':values['tvSpeed'],'pace_min':pace[0]+pace[1]/60,
          'cadence':int(values['tvStep'])}
 except (KeyError,ValueError,IndexError):return None

def meets_rules(data,profile):
 return bool(data and data['distance_km']>=profile['min_km'] and profile['pace_min']<=data['pace_min']<=profile['pace_max'] and profile['cadence_min']<=data['cadence']<=profile['cadence_max'])

def qualified(data,profile):
 return bool(meets_rules(data,profile) and data['distance_km']>=profile['finish_km'] and profile['pace_min']<=data['pace_min']<=profile['pace_max']-.25 and profile['cadence_min']+2<=data['cadence']<=profile['cadence_max'])

class Motion:
 def __init__(self,mumu,speed,cadence):
  self.m=mumu;self.speed=speed;self.cadence=cadence;self.stop=threading.Event();self.lock=threading.Lock();self.error=None
  self.path=None;self.wanted=None;self.arrived=False;self.heartbeat=time.monotonic();self.threads=[]
 def set_route(self,points):
  cumulative=[0.]
  for a,b in zip(points,points[1:]):cumulative.append(cumulative[-1]+distance(a,b))
  with self.lock:self.path=(points,cumulative,time.monotonic());self.wanted=points[0];self.arrived=False
 def start(self):
  def locations():
   try:
    while not self.stop.is_set():
     if time.monotonic()-self.heartbeat>15:raise RuntimeError('识别流程超时，已停止移动。')
     with self.lock:
      if self.path:
       points,cumulative,start=self.path;step=min(cumulative[-1],(time.monotonic()-start)*self.speed)
       self.wanted=interpolate(points,cumulative,step);point=dict(self.wanted);self.arrived=step>=cumulative[-1]
      else:point=None
     if point:self.m.location(point)
     self.stop.wait(1)
   except BaseException as e:self.error=e;self.stop.set()
  def shakes():
   start=time.monotonic();tick=0.;interval=60/self.cadence
   try:
    while not self.stop.wait(max(0,start+tick-time.monotonic())):
     self.m.shake();tick=(math.floor((time.monotonic()-start)/interval)+1)*interval
   except BaseException as e:self.error=e;self.stop.set()
  for fn in (locations,shakes):
   thread=threading.Thread(target=fn,daemon=True);self.threads.append(thread);thread.start()
 def close(self):
  self.stop.set()
  for thread in self.threads:thread.join(timeout=18)

class Runner:
 def __init__(self,appdir,datadir,update,cancel,campus_id='shgs-jiading',mumu=None):
  self.app=Path(appdir);self.data=Path(datadir);self.update=update;self.cancel=cancel
  self.profile=require_route(load_profile(self.app,campus_id));self.total=self.profile['required_checkpoints'];self.m=mumu if mumu is not None else MuMu()
  self.start_requested=False;self.resume_state=None;self.before_count=None;self.visited=[];self.passed=0;self.current_checkpoint=None;self.latest_metrics=None;self.initial_read=None
  load_points(self.app,self.data,self.profile);self.graph=graph_for(self.app,self.data,self.profile);self.started=False;self.motion=None;self.ocr=None
  self.session=self.data/'runs'/datetime.now().strftime('%Y%m%d-%H%M%S');self.session.mkdir(parents=True,exist_ok=True)
 def emit(self,title,detail='',**kw):
  if 'passed' in kw:self.passed=kw['passed']
  if 'checkpoint' in kw:self.current_checkpoint=kw['checkpoint']
  if kw.get('metrics'):self.latest_metrics=kw['metrics']
  if (self.started or self.start_requested) and kw.get('phase') not in ('completed','needs_review'):self.save_continuation()
  self.update(title=title,detail=detail,**kw)
  with (self.session/'events.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps({'time':datetime.now().isoformat(),'title':title,'detail':detail,**kw},ensure_ascii=False)+'\n')
 def save_continuation(self):
  value={'date':datetime.now().date().isoformat(),'campus_id':self.profile['campus_id'],'school':self.profile['school'],'app_version':self.profile['version'],'before_count':self.before_count,'session':str(self.session),'passed':self.passed,'visited':self.visited,'checkpoint':self.current_checkpoint,'metrics':self.latest_metrics}
  path=self.data/'active-run.json';tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8');tmp.replace(path)
 def capture_paused(self):
  try:
   ui=self.m.read_ui(True)
   if self.m.activity()==ACTIVE and any(n.get('id')=='tvPauseTime' and n.get('text') for n in ui.get('nodes',[])):
    value=metrics(ui)
    if value:self.latest_metrics=value;self.update(metrics=value)
    self.save_continuation()
  except Exception:pass
 def prepare_resume(self):
  saved=self.resume_state or {}
  if saved and not matches_record(saved,self.profile):raise RuntimeError('暂停记录属于其他校区，未执行继续。')
  self.emit('正在恢复当前记录','核对原记录、暂停状态和当前点位。',phase='checking')
  if saved.get('date') and saved['date']!=datetime.now().date().isoformat():raise RuntimeError('暂停记录日期已变化，请在小步点核对。')
  if 'RunAdvancedActivity' not in self.m.adb('shell','dumpsys','activity','activities').decode('utf8','replace'):raise RuntimeError('原记录已结束或不可用，无法继续。')
  if self.m.activity()!=ACTIVE:
   self.m.adb('shell','am','start','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-f','0x10200000','-n','run.xbud.android/run.xbud.android.mvp.ui.other.SplashActivity');self.wait(.6)
  ui=self.ui(True);text=''.join(n.get('text','') for n in ui.get('nodes',[]))
  if '超时结束' in text or '暂停时间已达到30分钟' in text:raise RuntimeError('原记录已暂停超时，无法继续，请在小步点处理超时提示。')
  if self.m.activity()!=ACTIVE or not any(n.get('id')=='tvPauseTime' and n.get('text') for n in ui.get('nodes',[])):raise RuntimeError('没有可继续的暂停记录，请在小步点核对。')
  current=metrics(ui);old=saved.get('metrics')
  if not current:raise RuntimeError('无法读取原记录的里程和用时，保持暂停。')
  def seconds(value):
   parts=[int(v) for v in value.split(':')];return sum(v*60**i for i,v in enumerate(reversed(parts)))
  if old and (abs(current['distance_km']-old['distance_km'])>.08 or abs(seconds(current['elapsed'])-seconds(old['elapsed']))>20):raise RuntimeError('当前记录与保存的暂停进度不一致，未执行继续。')
  self.before_count=saved.get('before_count');self.passed=int(saved.get('passed',0));self.visited=list(saved.get('visited',[]));self.current_checkpoint=saved.get('checkpoint');self.latest_metrics=current
  self.started=True;self.start_requested=True;self.ocr=OCR(self.app/'ocr_worker.ps1')
  if not self.click_id(ui,'btnGoMap'):self.tap_ref(622,986)
  self.wait(.4)
  read=read_checkpoint(self.m.screenshot(self.session/'resume-map.png'),self.ocr,self.profile,self.session)
  if not read.get('observed_name') and not read.get('name') and not read.get('all_passed'):
   read=recover_viewport(self.m,self.ocr,self.profile,self.session/'resume-viewport',self.calibration_context,self.wait,self.check_cancel)
  if read.get('reason')=='unsupported_checkpoint':
   name=read.get('observed_name')
   if name not in self.profile.get('checkpoint_catalog',{}):raise RuntimeError('当前点位不在附件2清单中，保持暂停。')
   self.calibrate_point(name);read['name']=name
  self.passed=max(self.passed,read.get('passed',0));self.initial_read=read
  # Validate the next route before pressing Continue.
  if read.get('name'):self.graph.route(self.m.gps(),self.profile['checkpoints'][read['name']],max_snap=self.profile.get('max_road_snap_m',35))
  elif not read.get('all_passed'):raise RuntimeError('无法确认当前目标，原记录保持暂停。')
  self.emit('已找到原记录','继续原来的 '+format(current['distance_km'],'.2f')+' 公里、'+str(self.passed)+'/'+str(self.total)+' 点位。',phase='preparing',metrics=current,passed=self.passed)
  self.check_cancel();self.resume_after_calibration();self.save_continuation()
 def check_cancel(self):
  if self.cancel.is_set():raise InterruptedError('已按要求暂停。')
 def wait(self,seconds):
  if self.cancel.wait(seconds):self.check_cancel()
 def screen_size(self):
  if getattr(self,'_screen_size',None):return self._screen_size
  if hasattr(self.m,'screen_size'):
   self._screen_size=self.m.screen_size();return self._screen_size
  return (900,1600)
 def _update_bounds(self,ui):
  if ui.get('package')!='run.xbud.android':return
  best=None;best_area=0
  for n in ui.get('nodes',[]):
   bounds=n.get('bounds') or ()
   if len(bounds)!=4:continue
   l,t,r,b=bounds;w=r-l;h=b-t
   if w>=200 and h>=300 and w*h>best_area:best=(int(l),int(t),int(r),int(b));best_area=w*h
  if best:self._window_bounds=best
 def _target_bounds(self):
  wb=getattr(self,'_window_bounds',None)
  if wb:return wb
  w,h=self.screen_size();return (0,0,w,h)
 def tap(self,x,y):self.m.adb('shell','input','tap',str(int(x)),str(int(y)))
 def tap_ref(self,rx,ry):
  l,t,r,b=self._target_bounds();bw,bh=r-l,b-t
  if (l,t,bw,bh)==(0,0,900,1600):self.tap(rx,ry)
  else:self.tap(round(l+rx*bw/900.0),round(t+ry*bh/1600.0))
 def swipe_ref(self,x1,y1,x2,y2,ms):
  l,t,r,b=self._target_bounds();bw,bh=r-l,b-t
  if (l,t,bw,bh)!=(0,0,900,1600):
   x1,y1=round(l+x1*bw/900.0),round(t+y1*bh/1600.0)
   x2,y2=round(l+x2*bw/900.0),round(t+y2*bh/1600.0)
  self.m.adb('shell','input','swipe',str(int(x1)),str(int(y1)),str(int(x2)),str(int(y2)),str(int(ms)))
 def click_id(self,ui,view_id):
  nodes=[n for n in ui.get('nodes',[]) if n.get('id')==view_id and len(n.get('bounds') or ())==4 and n['bounds'][2]>n['bounds'][0] and n['bounds'][3]>n['bounds'][1]]
  if not nodes:return False
  l,t,r,b=nodes[0]['bounds'];self.tap((l+r)/2,(t+b)/2);return True
 def long_press_id(self,ui,view_id,ms):
  nodes=[n for n in ui.get('nodes',[]) if n.get('id')==view_id and len(n.get('bounds') or ())==4 and n['bounds'][2]>n['bounds'][0] and n['bounds'][3]>n['bounds'][1]]
  if not nodes:return False
  l,t,r,b=nodes[0]['bounds'];cx,cy=int(round((l+r)/2)),int(round((t+b)/2))
  self.m.adb('shell','input','swipe',str(cx),str(cy),str(cx),str(cy),str(int(ms)));return True
 def click_text(self,ui,text):
  nodes=[n for n in ui.get('nodes',[]) if n.get('text')==text and len(n.get('bounds') or ())==4]
  if not nodes:return False
  l,t,r,b=nodes[0]['bounds'];self.tap((l+r)/2,(t+b)/2);return True
 def click_any_text(self,ui,candidates,exact_only=False):
  nodes=[n for n in ui.get('nodes',[]) if len(n.get('bounds') or ())==4]
  for text in candidates:
   exact=[n for n in nodes if n.get('text')==text]
   if exact:
    l,t,r,b=exact[0]['bounds'];self.tap((l+r)/2,(t+b)/2);return True
  if not exact_only:
   w,h=self.screen_size()
   for text in candidates:
    partial=[n for n in nodes if text in (n.get('text') or '') and (n['bounds'][2]-n['bounds'][0])<w*0.85 and (n['bounds'][3]-n['bounds'][1])<h*0.35]
    if partial:
     l,t,r,b=partial[0]['bounds'];self.tap((l+r)/2,(t+b)/2);return True
  return False
 def _tap_home_run_entry(self,ui):
  if self.click_id(ui,'btnMiddle'):return
  if self.click_any_text(ui,('开始跑步','去跑步','学分跑','阳光跑','校园跑','GO'),exact_only=True):return
  l0,t0,r0,b0=self._target_bounds();w,h=r0-l0,b0-t0
  for n in ui.get('nodes',[]):
   bounds=n.get('bounds') or ()
   if len(bounds)!=4:continue
   l,t,r,b=bounds;cx,cy=(l+r)/2,(t+b)/2;nid=(n.get('id') or '').lower()
   if (r-l)<w*0.45 and (b-t)<h*0.2 and (l0+w*0.32)<=cx<=(l0+w*0.68) and (t0+h*0.82)<=cy<=(t0+h*0.99):
    if any(k in nid for k in ('run','sport','start','go')) or n.get('clickable'):
     self.tap(cx,cy);return
  self.tap_ref(450,1507)
 def _dismiss_blocking_ui(self,activity):
  low=(activity or '').lower()
  if 'permission' in low or 'grantpermissions' in low:
   if hasattr(self.m,'grant_permissions'):self.m.grant_permissions('run.xbud.android',RUN_PERMISSIONS)
   try:
    ui=self.m.read_ui(True)
    self.click_any_text(ui,('始终允许','总是允许','仅在使用中允许','在使用时允许','仅在使用该应用时允许','允许','Allow','While using the app','Always allow'))
   except BaseException:pass
   return True
  try:ui=self.m.read_ui(True)
  except BaseException:return False
  if ui.get('package')=='run.xbud.android':
   self._update_bounds(ui)
   if self.click_id(ui,'btnScore') or self.click_text(ui,'学分跑'):return True
  if self.click_id(ui,'beizi_interstitial_ad_close_container_rl'):return True
  return self.click_any_text(ui,('同意并继续','以后再说','暂不更新','我知道了','知道了','关闭','取消','跳过'),exact_only=True)
 def ui(self,full=False):
  for _ in range(3):
   self.check_cancel();ui=self.m.read_ui(full)
   if ui.get('package')=='run.xbud.android':
    if full:self._update_bounds(ui)
    return ui
   self.wait(.3)
  raise RuntimeError('无法读取小步点页面。请打开原版小步点后重试。')
 def pause(self):
  if not self.started:return
  if self.motion:self.motion.close()
  if self.m.activity()!=ACTIVE:
   if 'RunAdvancedActivity' not in self.m.adb('shell','dumpsys','activity','activities').decode('utf8','replace'):return
   self.m.adb('shell','am','start','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-f','0x10200000','-n','run.xbud.android/run.xbud.android.mvp.ui.other.SplashActivity');time.sleep(.5)
   if self.m.activity()!=ACTIVE:return
  ui_now=self.m.read_ui(True)
  if not self.click_id(ui_now,'btnGoOperate'):self.tap_ref(55,1324)
  time.sleep(.3)
  ui=self.m.read_ui(True)
  if not any(n.get('text')=='继续' for n in ui.get('nodes',[])):
   if not self.click_id(ui,'btnPause'):self.tap_ref(450,1307)
   time.sleep(.5)
  self.m.screenshot(self.session/'paused.png')
 def route(self,target):
  start=self.motion.wanted if self.motion and self.motion.wanted else self.m.gps()
  points,stats=self.graph.route(start,target,max_snap=self.profile.get('max_road_snap_m',35))
  if len(points)<2:raise RuntimeError('路线长度不足。')
  self.motion.set_route(points);return stats
 def recover_map(self):
  self.pause();self.calibration_context()
  if not self.click_id(self.m.read_ui(True),'btnGoMap'):self.tap_ref(622,986)
  self.wait(.4)
  self.emit('正在恢复地图视图','目标离开可读区域，已暂停原记录，正在调整地图。',phase='preparing')
  value=recover_viewport(self.m,self.ocr,self.profile,self.session/'viewport-recovery',self.calibration_context,self.wait,self.check_cancel)
  if value.get('observed_name') and value['observed_name'] not in self.profile.get('checkpoint_catalog',{}) and not value.get('name'):raise RuntimeError('恢复后点位不在附件2清单中，记录保持暂停。')
  self.emit('地图目标已重新读出','已完整读取 '+str(value.get('observed_name') or '全部点位完成状态')+'。',phase='preparing')
  self.check_cancel();self.resume_after_calibration();return value
 def calibration_context(self,preparation=False):
  expected=PREP if preparation else ACTIVE
  if self.m.activity()!=expected:raise RuntimeError('校准页面已变化，停止操作。')
  if not preparation:
   ui=self.m.read_ui(True)
   if not any(n.get('id')=='tvPauseTime' and n.get('text') for n in ui.get('nodes',[])):raise RuntimeError('未能确认原记录暂停，不能校准。')
 def calibrate_point(self,name,preparation=False):
  if name not in self.profile.get('checkpoint_catalog',{}):raise RuntimeError('点位不在附件2清单中：'+name)
  if not preparation:
   self.pause();self.calibration_context()
   if not self.click_id(self.m.read_ui(True),'btnGoMap'):self.tap_ref(622,986)
   self.wait(.4)
  self.emit('正在校准点位','正在核对 '+name+' 的地图坐标，运动保持暂停。' if not preparation else '开始前核对 '+name+' 的地图坐标。',phase='preparing',checkpoint=name)
  proof=calibrate(self.m,name,self.profile,self.ocr,self.session/('calibration-'+name),lambda:self.calibration_context(preparation),self.wait,self.check_cancel,preparation=preparation)
  self.graph=store_point(self.app,self.data,self.profile,name,proof)
  self.emit('点位已通过复核',name+' 已校准并保存，独立误差 '+format(proof['independent_error_m'],'.2f')+' 米。',phase='preparing')
 def resume_after_calibration(self):
  self.calibration_context()
  if not self.click_id(self.m.read_ui(True),'btnGoOperate'):self.tap_ref(55,1324)
  self.wait(.3);self.calibration_context()
  if not self.click_id(self.m.read_ui(True),'btnKeepOn'):self.tap_ref(537,1307)
  self.wait(.4)
  ui=self.m.read_ui(True)
  if any(n.get('id')=='tvPauseTime' and n.get('text') for n in ui.get('nodes',[])):raise RuntimeError('原记录未能继续，保持暂停。')
  if not self.click_id(ui,'btnGoMap'):self.tap_ref(622,986)
  self.wait(.3)
 def prepare(self):
  self.emit('检查运行环境','连接 MuMu，检查已登录的小步点。',phase='checking',progress=12)
  if hasattr(self.m,'ensure_connected'):self.m.ensure_connected()
  state=self.m.adb('get-state').decode().strip()
  if state!='device':raise RuntimeError('MuMu 未连接，请先启动模拟器。')
  if hasattr(self.m,'grant_permissions'):self.m.grant_permissions('run.xbud.android',RUN_PERMISSIONS)
  activity=self.m.activity()
  if activity==ACTIVE or 'RunAdvancedActivity' in self.m.adb('shell','dumpsys','activity','activities').decode('utf8','replace'):raise RuntimeError('小步点里已有一条运动记录，请先处理该记录。')
  self.m.adb('shell','am','start','-n','run.xbud.android/run.xbud.android.mvp.ui.other.SplashActivity')
  deadline=time.monotonic()+20
  while time.monotonic()<deadline:
   self.check_cancel();activity=self.m.activity()
   if activity in (HOME,PREP):break
   if 'Login' in activity:raise RuntimeError('请先在小步点里登录，再返回助手继续。')
   self.wait(1)
  if activity not in (HOME,PREP):raise RuntimeError('小步点尚未进入首页，请完成页面提示后重试。')
  if activity==HOME:
   ui=self.ui(True);values=[n['text'] for n in ui['nodes'] if n.get('id')=='tvDistance']
   if not values or not values[0].isdigit():raise RuntimeError('无法核验首页次数，已停止自动开始。')
   self.before_count=int(values[0]);self.save_continuation();self._tap_home_run_entry(ui)
   prep_deadline=time.monotonic()+6;retried=False
   while time.monotonic()<prep_deadline:
    self.wait(1);activity=self.m.activity()
    if activity==PREP:break
    if self._dismiss_blocking_ui(activity):continue
    if activity==HOME and not retried:
     retried=True
     if hasattr(self.m,'screen_size'):
      try:self._screen_size=self.m.screenshot(self.session/'home-retry.png').size
      except BaseException:pass
     try:self._tap_home_run_entry(self.ui(True))
     except BaseException:self.tap_ref(450,1507)
  else:raise RuntimeError('请返回小步点首页后重新开始，以便核验次数。')
  if activity!=PREP:
   w,h=self.screen_size();wb=getattr(self,'_window_bounds',None)
   raise RuntimeError(f'无法打开运动准备页（当前页：{activity}，分辨率 {w}×{h}，窗口 {wb}）。请确认小步点在首页且已授予位置与运动权限。')
  prep_ui=self.ui(True)
  if not (self.click_id(prep_ui,'tvScore') or self.click_text(prep_ui,'学分跑')):self.tap_ref(537,70)
  self.m.location(self.profile['seed_wgs84']);self.m.wait_gps(self.profile['seed_wgs84']);self.wait(4)
  ui=self.ui(True)
  if not any(n.get('text')=='学分跑' for n in ui['nodes']):raise RuntimeError('无法确认学分跑准备页。')
  self.emit('环境已就绪','正在打开学分跑并读取首个点位。',phase='preparing',progress=28)
  self.ocr=OCR(self.app/'ocr_worker.ps1')
  observed=read_checkpoint(self.m.screenshot(self.session/'preparation.png'),self.ocr,self.profile,self.session)
  if self.profile.get('campus_id')=='shmcvc-north' and observed.get('observed_name') not in self.profile.get('checkpoint_catalog',{}):raise RuntimeError('无法确认北校区准备页的目标名称，未开始运动。')
  if observed.get('reason')=='unsupported_checkpoint' and observed.get('observed_name') in self.profile.get('checkpoint_catalog',{}):self.calibrate_point(observed['observed_name'],preparation=True)
  self.start_requested=True
  start_ui=self.ui(True)
  if not (self.click_id(start_ui,'btnStart') or self.click_any_text(start_ui,('开始跑步','开始运动','开始','GO'),exact_only=True)):self.tap_ref(450,1421)
  self.wait(3)
  if self.m.activity()!=ACTIVE:raise RuntimeError('未能进入学分跑，请检查原版应用提示。')
  self.started=True;self.save_continuation()
 def run(self):
  now=datetime.now()
  if self.profile.get('open_hour') is not None and self.profile.get('close_hour') is not None and not self.profile['open_hour']<=now.hour<self.profile['close_hour']:raise RuntimeError('当前不在配置的允许运动时段内。')
  try:
   (self.prepare_resume() if self.resume_state is not None else self.prepare());self.motion=Motion(self.m,self.profile['speed_mps'],self.profile['shake_commands_per_minute'])
   name=None;started=time.monotonic();last_metrics=0.;latest=None;misses=0;complete_frames=0;loop_index=0;visited=self.visited;motion_started=False;passed=self.passed;unknown=None;pass_offset=max(0,self.passed-len(visited))
   while time.monotonic()-started<60*self.profile.get('max_duration_minutes',20):
    self.check_cancel();self.motion.heartbeat=time.monotonic()
    if self.motion.error:raise RuntimeError('MuMu 控制失败：'+str(self.motion.error))
    if self.m.activity()!=ACTIVE:raise RuntimeError('小步点离开了运动页，已停止。')
    if self.initial_read is not None:read=self.initial_read;self.initial_read=None
    else:
     frame=self.m.screenshot(self.session/'latest.png');read=read_checkpoint(frame,self.ocr,self.profile,self.session)
    if not read.get('observed_name') and not read.get('name') and not read['all_passed']:
     misses+=1
     if misses>=3:
      self.emit('正在核对地图','连续三帧不可读，先暂停并恢复地图视图。',phase='preparing',passed=max(passed,read.get('passed',0)))
      read=self.recover_map();self.motion=Motion(self.m,self.profile['speed_mps'],self.profile['shake_commands_per_minute']);motion_started=False;misses=0
    else:misses=0
    complete_frames=complete_frames+1 if read['all_passed'] else 0
    passed=max(passed,min(self.total,read.get('passed',0)));unknown=read.get('observed_name') if read.get('reason')=='unsupported_checkpoint' else None
    if unknown:
     self.emit('正在核对新点位','已读取 '+unknown+'，正在检查是否配置路线。',phase='running',checkpoint=unknown,passed=passed)
     if unknown not in self.profile.get('checkpoint_catalog',{}):raise RuntimeError('点位“'+unknown+'”不在附件2清单中，已暂停并保留记录。')
     self.calibrate_point(unknown);self.check_cancel();self.resume_after_calibration()
     self.motion=Motion(self.m,self.profile['speed_mps'],self.profile['shake_commands_per_minute']);motion_started=False;read['name']=unknown;misses=0
    if read['name']:
     misses=0
     if read['name']!=name or not motion_started:
      if read['name']!=name and name and name not in visited:visited.append(name)
      passed=max(passed,min(self.total,len(visited)+pass_offset))
      name=read['name'];stats=self.route(self.profile['checkpoints'][name])
      self.emit('正在跑步','前往 '+name,phase='running',checkpoint=name,passed=passed,progress=min(85,30+passed*10),route_m=round(stats['distance_m']))
      if not motion_started:self.motion.start();motion_started=True
    if time.monotonic()-last_metrics>=5:
     latest=metrics(self.ui());last_metrics=time.monotonic()
     if latest:self.emit('正在跑步','全部点位已完成，正在核验里程。' if complete_frames>=2 else ('前往 '+name if name else '正在读取首个目标点位'),phase='running',metrics=latest,passed=self.total if complete_frames>=2 else passed)
    if complete_frames>=2:
     if qualified(latest,self.profile):
      self.finish(latest);return
     if self.motion.arrived or not motion_started:
      loop=self.profile['distance_loop'];target=loop[loop_index%len(loop)];loop_index+=1;waypoints={**self.profile['checkpoints'],**self.profile.get('loop_waypoints',{})};self.route(waypoints[target])
      if not motion_started:self.motion.start();motion_started=True
    self.wait(1)
   raise RuntimeError('运行达到配置的时长上限，已自动暂停。')
  finally:
   if self.motion:self.motion.close()
   if self.start_requested and self.m.activity()==ACTIVE:self.started=True
   if self.started:self.pause();self.capture_paused()
   if self.ocr:self.ocr.close()
 def finish(self,data):
  self.emit('正在核验成绩','停止移动并检查原版应用的合格提示。',phase='finishing',progress=92,metrics=data)
  self.pause()
  if not self.long_press_id(self.m.read_ui(True),'btnFinish',3100):self.swipe_ref(357,1307,357,1307,3100)
  self.wait(1)
  ui=self.ui(True);texts=''.join(n.get('text','') for n in ui['nodes'])
  self.m.screenshot(self.session/'qualification.png')
  if '本次跑步已满足所有要求' not in texts:raise RuntimeError('原版应用未明确确认全部要求达标，记录已保留，等待你检查。')
  if self.before_count is None:
   self.started=False;self.start_requested=False
   self.emit('已达要求，等待确认结束','旧版记录缺少开始前次数，请在小步点确认结束。',phase='needs_review',action='open-app',resume_allowed=False,metrics=data,passed=self.total)
   return
  save_json(self.data/'pending-result.json',{'date':datetime.now().date().isoformat(),'campus_id':self.profile['campus_id'],'school':self.profile['school'],'checkpoints':self.total,'metrics':data,'status':'awaiting_save_confirmation'})
  if not self.click_text(ui,'结束运动'):raise RuntimeError('已达到要求，但无法定位结束按钮，请在小步点确认。')
  self.started=False;self.wait(3);self.m.screenshot(self.session/'saved-result.png')
  self.m.adb('shell','input','keyevent','4');self.wait(2)
  if self.m.activity()!=HOME:raise RuntimeError('运动已结束，请在小步点核对保存结果。')
  ui=self.ui();values=[n['text'] for n in ui['nodes'] if n.get('id')=='tvDistance']
  if not values or not values[0].isdigit() or int(values[0])<=self.before_count:raise RuntimeError('记录已结束，首页次数尚未增加，请检查同步状态。')
  result={'date':datetime.now().date().isoformat(),'campus_id':self.profile['campus_id'],'school':self.profile['school'],'metrics':data,'checkpoints':self.total,'count_before':self.before_count,'count_after':int(values[0]),'app_confirmed_qualified':True,'session':str(self.session)}
  save_json(self.data/'last-result.json',result);(self.data/'active-run.json').unlink(missing_ok=True);(self.data/'pending-result.json').unlink(missing_ok=True);self.m.screenshot(self.session/'count-updated.png')
  self.emit('本次任务已完成','小步点已确认达标，次数已增加。',phase='completed',progress=100,result=result,metrics=data,passed=self.total)
