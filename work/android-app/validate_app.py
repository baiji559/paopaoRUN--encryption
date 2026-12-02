"""Recorded-frame and fake-device tests. Never creates an actual exercise."""
import sys,os,json,tempfile,threading,unittest,urllib.request,urllib.error
from pathlib import Path
from datetime import datetime
from unittest.mock import patch
from PIL import Image
APP=Path(__file__).parent;ROOT=APP.parents[1];CORE=ROOT/'work/mumu';sys.path[:0]=[str(APP),str(CORE)]
os.environ['TEMP']=os.environ['TMP']=str(ROOT/'temp')
from vision_runner import OCR,read_checkpoint,checkpoint_name,checkpoint_label
from runner_engine import Runner,Motion,metrics,qualified,ACTIVE,HOME
import runner_engine
from bridge_server import Bridge,make_handler
from http.server import ThreadingHTTPServer

class FakeMotion:
 def __init__(self,*args):self.wanted=None;self.arrived=True;self.error=None;self.heartbeat=0;self.stop=threading.Event()
 def set_route(self,points):self.wanted=points[-1];self.arrived=True
 def start(self):pass
 def close(self):self.stop.set()
class FakeDevice:
 def __init__(self,gps):self.stage='active';self.commands=[];self.fix=gps
 def gps(self):return self.fix
 def activity(self):return HOME if self.stage=='home' else ACTIVE
 def screenshot(self,path=None):
  image=Image.new('RGB',(900,1600),'white')
  if path:image.save(path)
  return image
 def adb(self,*args,**kw):
  self.commands.append(args)
  if 'swipe' in args:self.stage='qualification'
  elif args[-3:]==('tap','55','1324') and self.stage=='active':self.stage='controls'
  elif args[-3:]==('tap','450','1307'):self.stage='paused'
  elif args[-3:]==('tap','230','1534'):self.stage='saved'
  elif args[-2:]==('keyevent','4'):self.stage='home'
  return b''
 def read_ui(self,full=False):
  base=[{'id':'tvDistance','text':'1.20'},{'id':'tvTime','text':'00:06:14'},{'id':'tvSpeed','text':"5'12\""},{'id':'tvStep','text':'80'}]
  if self.stage=='paused':base.append({'text':'继续'})
  if self.stage=='qualification':base=[{'text':'本次跑步已满足所有要求！'},{'text':'结束运动','bounds':[24,1498,438,1568]}]
  if self.stage=='home':base=[{'id':'tvDistance','text':'5'}]
  return {'package':'run.xbud.android','nodes':base}
class NoOCR:
 def close(self):pass
class FakeRunner(Runner):
 def prepare(self):self.before_count=4;self.started=True;self.start_requested=True;self.ocr=NoOCR()
 def wait(self,seconds):self.check_cancel()
 def ui(self,full=False):return self.m.read_ui(full)

class ResumeDevice(FakeDevice):
 def __init__(self,gps):
  super().__init__(gps);self.stage='paused';self.expired=False;self.gone=False;self.view='controls';self.data={'distance_km':.3,'elapsed':'00:01:50','pace':"6'02\"",'pace_min':6+2/60,'cadence':63}
 def activity(self):return HOME if self.gone else ACTIVE
 def adb(self,*args,**kwargs):
  self.commands.append(args)
  if args==('shell','dumpsys','activity','activities'):return b'' if self.gone else b'ActivityRecord run.xbud.android/.mvp.ui.sport.run.RunAdvancedActivity'
  if args[-3:]==('tap','622','986'):self.view='map'
  elif args[-3:]==('tap','55','1324'):self.view='controls'
  elif args[-3:]==('tap','537','1307') and self.stage=='paused':self.stage='active'
  elif args[-3:]==('tap','450','1307'):self.stage='paused'
  return b''
 def read_ui(self,full=False):
  if self.expired:return {'package':'run.xbud.android','nodes':[{'id':'tv_title','text':'超时结束'},{'id':'tv_msg','text':'暂停时间已达到30分钟'}]}
  m=self.data;nodes=[{'id':'tvDistance','text':str(m['distance_km'])},{'id':'tvTime','text':m['elapsed']},{'id':'tvSpeed','text':m['pace']},{'id':'tvStep','text':str(m['cadence'])}]
  if self.stage=='paused':nodes.extend([{'id':'tvPauseTime','text':'25分钟后自动结束'},{'text':'继续'}])
  return {'package':'run.xbud.android','nodes':nodes}

class AppTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'temp');self.data=Path(self.tmp.name)
  (self.data/'selected-campus.json').write_text(json.dumps({'campus_id':'shgs-jiading'}),encoding='utf8')
 def tearDown(self):self.tmp.cleanup()
 def test_unknown_checkpoint_is_not_guessed(self):
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'))
  self.assertIsNone(checkpoint_name('下一个点位：2号点 未知位置',profile))
 def test_unknown_label_remains_visible_but_cannot_select_a_route(self):
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'))
  self.assertEqual(checkpoint_label('下一个点位：2号点\n西2号点'),'西2号点')
  self.assertIsNone(checkpoint_name('下一个点位：2号点\n西2号点',profile))
  self.assertIsNone(checkpoint_label('西3号点 / 西5号点'))
 def test_unknown_point_preserves_observed_progress_and_pauses(self):
  events=[];r=FakeRunner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=FakeDevice(r.profile['seed_wgs84'])
  frame={'name':None,'observed_name':'西9号点','all_passed':False,'passed':1,'reason':'unsupported_checkpoint'}
  with patch.object(runner_engine,'Motion',FakeMotion),patch.object(runner_engine,'read_checkpoint',return_value=frame),patch.object(runner_engine,'datetime') as dt:
   dt.now.return_value=datetime(2026,11,30,12)
   with self.assertRaisesRegex(RuntimeError,'西9号点.*不在附件2'):r.run()
  self.assertEqual(events[-1]['passed'],1);self.assertEqual(r.m.stage,'paused');self.assertFalse(any('swipe' in x for x in r.m.commands))
 def test_point_progress_updates_even_when_target_is_unreadable(self):
  events=[];r=FakeRunner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=FakeDevice(r.profile['seed_wgs84']);frame={'name':None,'all_passed':False,'passed':1}
  with patch.object(runner_engine,'Motion',FakeMotion),patch.object(runner_engine,'read_checkpoint',return_value=frame),patch.object(r,'recover_map',side_effect=RuntimeError('调整地图后仍无法完整读取目标点位，记录保持暂停。')) as recover,patch.object(runner_engine,'datetime') as dt:
   dt.now.return_value=datetime(2026,11,30,12)
   with self.assertRaisesRegex(RuntimeError,'调整地图后仍无法完整读取'):r.run()
  recover.assert_called_once();self.assertEqual(events[-1]['passed'],1);self.assertFalse(any('None' in e.get('detail','') for e in events));self.assertEqual(r.m.stage,'paused')
 def test_current_failure_crop_and_new_west_one_frame(self):
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));ocr=OCR(APP/'ocr_worker.ps1')
  try:
   cropped=ROOT/'Runner/data/runs/20261130-123409/point-505351640000000.png'
   self.assertEqual(checkpoint_name(ocr.read(cropped)['text'],profile),'西1号点')
   value=read_checkpoint(Image.open(APP/'bugfix-20261130/paused-map-west1.png'),ocr,profile,self.data)
   self.assertEqual(value['name'],'西1号点');self.assertEqual(value['passed'],1)
   from campus_routes import RoadGraph
   route,stats=RoadGraph(APP/'assets/campus-graph.json').route(profile['checkpoints']['西3号点'],profile['checkpoints']['西1号点'])
   self.assertLess(stats['target_road_gap_m'],1);self.assertGreater(stats['distance_m'],100)
  finally:ocr.close()
 def test_qualification_requires_every_metric(self):
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));data={'distance_km':1.2,'pace_min':5.5,'cadence':80}
  self.assertTrue(qualified(data,profile))
  for key,value in [('distance_km',.99),('pace_min',10.1),('cadence',39)]:self.assertFalse(qualified({**data,key:value},profile))
 def test_fake_workflow_finishes_only_after_all_five_and_confirms_count(self):
  events=[];r=FakeRunner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=FakeDevice(r.profile['seed_wgs84'])
  names=['西3号点','西5号点','操场1','操场5','操场4']
  frames=[{'name':n,'all_passed':False,'passed':i} for i,n in enumerate(names)]+[{'name':None,'all_passed':True,'passed':5}]*2
  with patch.object(runner_engine,'Motion',FakeMotion),patch.object(runner_engine,'read_checkpoint',side_effect=frames),patch.object(runner_engine,'datetime') as dt:
   dt.now.return_value=datetime(2026,11,29,12);r.run()
  result=json.loads((self.data/'last-result.json').read_text(encoding='utf8'))
  self.assertEqual(result['count_after'],5);self.assertEqual(events[-1]['phase'],'completed');self.assertFalse((self.data/'pending-result.json').exists())
 def test_cancellation_pauses_existing_job_without_ending_it(self):
  cancel=threading.Event();r=FakeRunner(APP,self.data,lambda **v:None,cancel);r.m=FakeDevice(r.profile['seed_wgs84']);cancel.set()
  with patch.object(runner_engine,'Motion',FakeMotion),patch.object(runner_engine,'datetime') as dt:
   dt.now.return_value=datetime(2026,11,29,12)
   with self.assertRaises(InterruptedError):r.run()
  self.assertEqual(r.m.stage,'paused');self.assertFalse(any('swipe' in x for x in r.m.commands))
 def test_automatic_open_after_completion_waits_for_explicit_repeat(self):
  result={'date':datetime.now().date().isoformat(),'metrics':{},'count_before':3,'count_after':4}
  (self.data/'last-result.json').write_text(json.dumps(result))
  b=Bridge(ROOT,self.data,APP);self.assertEqual(b.start(automatic=True)['reason'],'repeat_requires_click');self.assertIsNone(b.thread)
 def test_pending_save_blocks_duplicate_start(self):
  (self.data/'pending-result.json').write_text('{}');b=Bridge(ROOT,self.data,APP)
  self.assertEqual(b.start()['reason'],'pending_result');self.assertIsNone(b.thread)
 def test_previous_day_is_not_shown_as_completed_today(self):
  (self.data/'last-result.json').write_text(json.dumps({'date':'2026-11-29','metrics':{'distance_km':1.06}}))
  with patch('bridge_server.datetime') as clock:
   clock.now.return_value=datetime(2026,11,30,12);b=Bridge(ROOT,self.data,APP)
  self.assertEqual(b.state['phase'],'ready');self.assertIsNone(b.state['metrics']);self.assertEqual(b.state['passed'],0)
 def test_paused_state_survives_backend_upgrade(self):
  saved={'phase':'error','title':'已暂停并保留记录','detail':'新点位尚未配置','action':'open-app','passed':1,'metrics':{'distance_km':.33}}
  (self.data/'state.json').write_text(json.dumps(saved),encoding='utf8')
  b=Bridge(ROOT,self.data,APP);self.assertEqual(b.state['phase'],'error');self.assertEqual(b.state['passed'],1);self.assertEqual(b.state['metrics']['distance_km'],.33)
 def test_environment_check_retains_paused_record_in_background(self):
  saved={'phase':'paused','title':'记录暂停','detail':'保留记录','action':'open-app','passed':1,'metrics':{'distance_km':.33}}
  (self.data/'state.json').write_text(json.dumps(saved),encoding='utf8');b=Bridge(ROOT,self.data,APP)
  with patch.object(b,'environment',return_value={'python':True}),patch.object(b.m,'adb',return_value=b'ActivityRecord run.xbud.android/.mvp.ui.sport.run.RunAdvancedActivity'),patch.object(b.m,'activity',return_value='local.xbud.runner/.MainActivity'):
   self.assertTrue(b.check());b.thread.join(timeout=5)
  self.assertEqual(b.state['phase'],'paused');self.assertEqual(b.state['passed'],1);self.assertEqual(b.state['metrics']['distance_km'],.33)
 def test_official_catalog_covers_fifteen_and_does_not_invent_gps(self):
  from checkpoint_calibration import catalog
  points=catalog(APP)['points'];self.assertEqual(len(points),15);self.assertIn('操场3',points);self.assertIn('操场2',points);self.assertIn('西4号点',points);self.assertIn('5号点',points)
  self.assertTrue(all(not p['coordinates_from_pdf'] for p in points.values()))
 def test_numbered_address_is_not_confused_with_sequence_number(self):
  self.assertEqual(checkpoint_label('下一个点位：2号点 3号点'),'3号点')
  self.assertEqual(checkpoint_label('下一个点位：5号点 1号点'),'1号点')
  self.assertEqual(checkpoint_label('固定点 2号点'),'2号点')
  self.assertIsNone(checkpoint_label('下一个点位：2号点'))
  self.assertIsNone(checkpoint_label('3号点'))
 def test_bad_calibration_and_wrong_name_are_not_cached(self):
  from checkpoint_calibration import store_point
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'))
  proof={'verified_name':'操场3','coordinate':profile['seed_wgs84'],'origin':profile['seed_wgs84'],'spread_m':.3,'independent_error_m':4}
  with self.assertRaises(RuntimeError):store_point(APP,self.data,profile,'操场3',proof)
  with self.assertRaises(RuntimeError):store_point(APP,self.data,profile,'操场3',{**proof,'verified_name':'操场2','independent_error_m':.5})
  self.assertFalse((self.data/'calibrated-checkpoints.json').exists());self.assertNotIn('操场3',profile['checkpoints'])
 def test_official_field_point_can_be_learned_and_reloaded(self):
  from checkpoint_calibration import store_point,load_points
  from campus_vision import offset_point
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'))
  proof={'verified_name':'操场3','coordinate':offset_point(profile['checkpoints']['操场4'],30,20),'origin':profile['checkpoints']['操场4'],'spread_m':.3,'independent_error_m':.5}
  graph=store_point(APP,self.data,profile,'操场3',proof);self.assertIn('操场3',profile['checkpoints'])
  fresh=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));load_points(APP,self.data,fresh);self.assertEqual(fresh['checkpoints']['操场3'],proof['coordinate'])
  route,stats=graph.route(proof['origin'],proof['coordinate']);self.assertLess(stats['distance_m'],100)
 def test_new_catalog_point_calibrates_without_new_record_then_finishes(self):
  events=[];r=FakeRunner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=FakeDevice(r.profile['seed_wgs84'])
  frames=[{'name':'操场4','all_passed':False,'passed':0},{'name':None,'observed_name':'操场3','reason':'unsupported_checkpoint','all_passed':False,'passed':1}]+[{'name':n,'all_passed':False,'passed':i+2} for i,n in enumerate(['操场1','操场5','西3号点'])]+[{'name':None,'all_passed':True,'passed':5}]*2
  def learn(name):r.profile['checkpoints'][name]=r.profile['checkpoints']['操场4']
  with patch.object(runner_engine,'Motion',FakeMotion),patch.object(runner_engine,'read_checkpoint',side_effect=frames),patch.object(r,'calibrate_point',side_effect=learn) as learn_call,patch.object(r,'resume_after_calibration') as resume_call,patch.object(runner_engine,'datetime') as dt:
   dt.now.return_value=datetime(2026,11,30,15);r.run()
  learn_call.assert_called_once_with('操场3');resume_call.assert_called_once();self.assertEqual(events[-1]['phase'],'completed');self.assertEqual(sum('swipe' in cmd for cmd in r.m.commands),1)
 def test_failed_new_point_calibration_keeps_record_paused(self):
  events=[];r=FakeRunner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=FakeDevice(r.profile['seed_wgs84'])
  frame={'name':None,'observed_name':'操场3','reason':'unsupported_checkpoint','all_passed':False,'passed':1}
  with patch.object(runner_engine,'Motion',FakeMotion),patch.object(runner_engine,'read_checkpoint',return_value=frame),patch.object(r,'calibrate_point',side_effect=RuntimeError('独立复核失败')),patch.object(r,'resume_after_calibration') as resume_call,patch.object(runner_engine,'datetime') as dt:
   dt.now.return_value=datetime(2026,11,30,15)
   with self.assertRaisesRegex(RuntimeError,'独立复核失败'):r.run()
  resume_call.assert_not_called();self.assertEqual(r.m.stage,'paused');self.assertFalse(any('swipe' in x for x in r.m.commands))
 def test_recorded_new_field_three_is_read_as_official_unlearned_point(self):
  from checkpoint_calibration import load_points
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));load_points(APP,self.data,profile);ocr=OCR(APP/'ocr_worker.ps1')
  try:
   read=read_checkpoint(Image.open(ROOT/'Runner/data/runs/20261130-151757/latest.png'),ocr,profile,self.data)
   self.assertEqual(read['observed_name'],'操场3');self.assertEqual(read['passed'],1);self.assertEqual(read['reason'],'unsupported_checkpoint')
  finally:ocr.close()
 def test_paused_map_calibration_replays_real_geometry_and_restores_gps(self):
  from checkpoint_calibration import calibrate,load_points
  folder=APP/'bugfix-20261130/calibration';plan=json.loads((folder/'sample-plan.json').read_text(encoding='utf8'))
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));load_points(APP,self.data,profile)
  class MapDevice:
   def __init__(self):self.fix=plan['origin'];self.history=[];self.index=0
   def gps(self):return self.fix
   def location(self,p):self.fix=p;self.history.append(p)
   def wait_gps(self,p):return p
   def adb(self,*args):return b''
   def screenshot(self,p):
    f=['base.png','west.png','north.png','independent.png'][min(3,self.index)];self.index+=1;return Image.open(folder/f).copy()
  m=MapDevice()
  with patch('checkpoint_calibration.read_checkpoint',return_value={'observed_name':'西1号点'}):
   proof=calibrate(m,'西1号点',profile,None,self.data/'calibration',lambda:None,lambda s:None,lambda:None)
  self.assertLess(proof['spread_m'],3);self.assertLess(proof['independent_error_m'],3);self.assertEqual(m.history[-1],plan['origin'])
 def test_live_preparation_samples_pass_independent_geometry_check(self):
  from checkpoint_calibration import target_camera
  from campus_vision import target_position
  from mumu_bridge import distance
  folder=APP/'annex2-20261130/preparation-live/samples';proof=json.loads((folder/'proof.json').read_text(encoding='utf8'))
  frames=[Image.open(folder/('sample-'+str(i)+'-0-0.png')) for i in range(3)];camera=target_camera(list(zip(frames,proof['sample_gps'])))
  for frame,gps in zip(frames,proof['sample_gps']):self.assertLess(distance(target_position(frame,gps,camera),proof['coordinate']),3)
  self.assertLess(proof['independent_error_m'],1)
 def test_failed_independent_probe_restores_original_gps(self):
  from checkpoint_calibration import calibrate,load_points
  from campus_vision import target_position,offset_point
  folder=APP/'bugfix-20261130/calibration';plan=json.loads((folder/'sample-plan.json').read_text(encoding='utf8'));profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));load_points(APP,self.data,profile)
  class MapDevice:
   def __init__(self):self.fix=plan['origin'];self.history=[];self.index=0
   def gps(self):return self.fix
   def location(self,p):self.fix=p;self.history.append(p)
   def wait_gps(self,p):return p
   def adb(self,*args):return b''
   def screenshot(self,p):
    f=['base.png','west.png','north.png','independent.png'][min(3,self.index)];self.index+=1;return Image.open(folder/f).copy()
  m=MapDevice();calls=[0]
  def inconsistent(frame,gps,camera):
   calls[0]+=1;value=target_position(frame,gps,camera)
   return {**value,**offset_point(value,10,0)} if calls[0]==4 else value
  with patch('checkpoint_calibration.read_checkpoint',return_value={'observed_name':'西1号点'}),patch('checkpoint_calibration.target_position',side_effect=inconsistent):
   with self.assertRaisesRegex(RuntimeError,'独立复核失败'):calibrate(m,'西1号点',profile,None,self.data/'bad-calibration',lambda:None,lambda s:None,lambda:None)
  self.assertEqual(m.history[-1],plan['origin']);self.assertFalse((self.data/'calibrated-checkpoints.json').exists())
 def test_new_road_point_outside_reviewed_graph_is_not_cached(self):
  from checkpoint_calibration import store_point
  from campus_vision import offset_point
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));proof={'verified_name':'西2号点','coordinate':offset_point(profile['seed_wgs84'],500,0),'origin':profile['seed_wgs84'],'spread_m':.2,'independent_error_m':.2}
  with self.assertRaises(ValueError):store_point(APP,self.data,profile,'西2号点',proof)
  self.assertNotIn('西2号点',profile['checkpoints']);self.assertFalse((self.data/'calibrated-checkpoints.json').exists())
 def test_clipped_target_window_is_not_guessed(self):
  from vision_runner import target_pin,info_windows
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));frame=Image.open(ROOT/'Runner/data/runs/20261130-155536/latest.png')
  self.assertIsNone(target_pin(frame));self.assertTrue(any(b[2]==900 for b in info_windows(frame)))
  class NoRead:
   def read(self,p):raise AssertionError('Clipped text must not be guessed')
  value=read_checkpoint(frame,NoRead(),profile,self.data);self.assertIsNone(value['name']);self.assertEqual(value['passed'],2)
 def test_unreadable_target_window_prevents_false_completion(self):
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));frame=Image.open(ROOT/'Runner/data/runs/20261130-155536/latest.png')
  with patch('vision_runner.passed_markers',return_value=[{}]*5):value=read_checkpoint(frame,None,profile,self.data)
  self.assertFalse(value['all_passed']);self.assertEqual(value['reason'],'target_window_unreadable')
 def test_complete_information_window_is_read_when_pin_is_missing(self):
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));ocr=OCR(APP/'ocr_worker.ps1');frame=Image.open(APP/'viewport-fix-20261130/live-paused/viewport-0.png')
  try:
   with patch('vision_runner.target_pin',return_value=None):value=read_checkpoint(frame,ocr,profile,self.data)
   self.assertEqual(value['name'],'西5号点');self.assertEqual(value['read_from'],'info_window');self.assertEqual(value['passed'],2)
  finally:ocr.close()
 def test_viewport_recovery_reads_live_captured_target_without_gps_changes(self):
  from vision_runner import recover_viewport
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));ocr=OCR(APP/'ocr_worker.ps1')
  class ViewDevice:
   def __init__(self):self.commands=[]
   def adb(self,*args):self.commands.append(args);return b''
   def screenshot(self,p):return Image.open(APP/'viewport-fix-20261130/live-paused/viewport-0.png').copy()
   def location(self,p):raise AssertionError('Viewport recovery must not change GPS')
   def shake(self):raise AssertionError('Viewport recovery must not add steps')
  m=ViewDevice()
  try:
   value=recover_viewport(m,ocr,profile,self.data,lambda:None,lambda s:None,lambda:None)
   self.assertEqual(value['name'],'西5号点');self.assertEqual(value['passed'],2);self.assertEqual(sum('swipe' in c for c in m.commands),1)
  finally:ocr.close()
 def test_exhausted_viewport_recovery_is_bounded(self):
  from vision_runner import recover_viewport
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'))
  class BlankDevice:
   def __init__(self):self.commands=[]
   def adb(self,*args):self.commands.append(args);return b''
   def screenshot(self,p):return Image.new('RGB',(900,1600),'white')
  m=BlankDevice()
  with self.assertRaisesRegex(RuntimeError,'记录保持暂停'):recover_viewport(m,None,profile,self.data,lambda:None,lambda s:None,lambda:None)
  self.assertEqual(sum('swipe' in c for c in m.commands),6)
 def test_same_target_after_recovery_replans_without_extra_passed_point(self):
  events=[];r=FakeRunner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=FakeDevice(r.profile['seed_wgs84'])
  frames=[{'name':'西5号点','all_passed':False,'passed':0}]+[{'name':None,'all_passed':False,'passed':0}]*3+[{'name':n,'all_passed':False,'passed':i+1} for i,n in enumerate(['西1号点','操场4','操场1','操场5'])]+[{'name':None,'all_passed':True,'passed':5}]*2
  with patch.object(runner_engine,'Motion',FakeMotion),patch.object(runner_engine,'read_checkpoint',side_effect=frames),patch.object(r,'recover_map',return_value={'name':'西5号点','observed_name':'西5号点','all_passed':False,'passed':0}) as recover,patch.object(runner_engine,'datetime') as dt:
   dt.now.return_value=datetime(2026,11,30,16);r.run()
  recover.assert_called_once();replans=[e for e in events if e.get('detail')=='前往 西5号点' and 'route_m' in e];self.assertEqual(len(replans),2);self.assertTrue(all(e['passed']==0 for e in replans));self.assertEqual(events[-1]['phase'],'completed')
 def test_foreground_reader_retries_transient_and_ignores_background_tasks(self):
  from mumu_bridge import MuMu
  m=MuMu();dumps=[b'ActivityRecord u0 other.app/.Background',b'mResumedActivity: ActivityRecord{abc u0 run.xbud.android/.mvp.ui.other.MainActivity t10}']
  with patch.object(m,'adb',side_effect=dumps) as adb,patch('mumu_bridge.time.sleep'):
   self.assertEqual(m.activity(),HOME);self.assertEqual(adb.call_count,2)
 def test_foreground_reader_stops_after_three_failed_checks(self):
  from mumu_bridge import MuMu
  m=MuMu()
  with patch.object(m,'adb',return_value=b'ActivityRecord u0 other.app/.Background') as adb,patch('mumu_bridge.time.sleep'):
   with self.assertRaisesRegex(RuntimeError,'three checks'):m.activity()
  self.assertEqual(adb.call_count,3)
 def resume_fixture(self):
  r=FakeRunner(APP,self.data,lambda **kw:None,threading.Event());r.m=ResumeDevice(r.profile['seed_wgs84']);r.resume_state={'date':datetime.now().date().isoformat(),'metrics':dict(r.m.data),'passed':2,'visited':['操场4','西1号点'],'checkpoint':'西5号点','before_count':4};return r
 def test_resume_attaches_original_and_keeps_distance_points_and_baseline(self):
  r=self.resume_fixture()
  with patch.object(runner_engine,'OCR',return_value=NoOCR()),patch.object(runner_engine,'read_checkpoint',return_value={'name':'西5号点','observed_name':'西5号点','passed':2,'all_passed':False}):r.prepare_resume()
  self.assertEqual(r.m.stage,'active');self.assertEqual(r.passed,2);self.assertEqual(r.latest_metrics['distance_km'],.3);self.assertEqual(r.before_count,4)
  self.assertFalse(any(cmd[-3:]==('tap','450','1421') for cmd in r.m.commands));saved=json.loads((self.data/'active-run.json').read_text(encoding='utf8'));self.assertEqual(saved['before_count'],4);self.assertEqual(saved['passed'],2)
 def test_resume_rejects_expired_without_pressing_continue_or_start(self):
  r=self.resume_fixture();r.m.expired=True
  with self.assertRaisesRegex(RuntimeError,'暂停超时'):r.prepare_resume()
  self.assertFalse(any(cmd[-3:] in [('tap','450','1421'),('tap','537','1307')] for cmd in r.m.commands));self.assertFalse(r.start_requested)
 def test_resume_rejects_missing_record_without_launching_new_record(self):
  r=self.resume_fixture();r.m.gone=True
  with self.assertRaisesRegex(RuntimeError,'原记录已结束'):r.prepare_resume()
  self.assertFalse(any('tap' in cmd or 'start' in cmd for cmd in r.m.commands))
 def test_resume_rejects_changed_record_identity(self):
  r=self.resume_fixture();r.resume_state['metrics']['distance_km']=.8
  with self.assertRaisesRegex(RuntimeError,'进度不一致'):r.prepare_resume()
  self.assertEqual(r.m.stage,'paused');self.assertFalse(any(cmd[-3:]==('tap','537','1307') for cmd in r.m.commands))
 def test_resume_unreadable_target_does_not_press_continue(self):
  r=self.resume_fixture()
  with patch.object(runner_engine,'OCR',return_value=NoOCR()),patch.object(runner_engine,'read_checkpoint',return_value={'name':None,'observed_name':None,'passed':2,'all_passed':False}),patch.object(runner_engine,'recover_viewport',side_effect=RuntimeError('地图不可读')):
   with self.assertRaisesRegex(RuntimeError,'地图不可读'):r.prepare_resume()
  self.assertEqual(r.m.stage,'paused');self.assertFalse(any(cmd[-3:]==('tap','537','1307') for cmd in r.m.commands))
 def test_resume_continues_remaining_points_without_reset_or_new_start(self):
  events=[]
  class ContinuingRunner(FakeRunner):
   def prepare_resume(self):
    self.before_count=4;self.started=True;self.start_requested=True;self.ocr=NoOCR();self.passed=2;self.visited=['操场4','西1号点'];self.initial_read={'name':'西5号点','all_passed':False,'passed':2}
  r=ContinuingRunner(APP,self.data,lambda **v:events.append(v),threading.Event());r.resume_state={};r.m=FakeDevice(r.profile['seed_wgs84'])
  frames=[{'name':'操场1','passed':3,'all_passed':False},{'name':'操场5','passed':4,'all_passed':False}]+[{'name':None,'passed':5,'all_passed':True}]*2
  with patch.object(runner_engine,'Motion',FakeMotion),patch.object(runner_engine,'read_checkpoint',side_effect=frames),patch.object(runner_engine,'datetime') as dt:
   dt.now.return_value=datetime(2026,11,30,16);r.run()
  self.assertEqual(events[-1]['phase'],'completed');self.assertEqual(events[-1]['result']['count_before'],4);self.assertEqual(events[-1]['result']['count_after'],5);self.assertFalse((self.data/'active-run.json').exists());self.assertFalse(any(cmd[-3:]==('tap','450','1421') for cmd in r.m.commands))
 def test_old_record_without_baseline_hands_qualified_finish_to_user(self):
  events=[];r=FakeRunner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=FakeDevice(r.profile['seed_wgs84']);r.started=True;r.start_requested=True;r.before_count=None
  r.finish({'distance_km':1.2,'pace_min':5.2,'cadence':80})
  self.assertEqual(events[-1]['phase'],'needs_review');self.assertFalse(r.started);self.assertFalse(r.start_requested);self.assertFalse((self.data/'last-result.json').exists());self.assertFalse(any(cmd[-3:]==('tap','230','1534') for cmd in r.m.commands))
 def test_paused_auto_launch_requires_explicit_resume_click(self):
  b=Bridge(ROOT,self.data,APP);b.update(phase='paused',action='open-app',metrics={'distance_km':.3,'elapsed':'00:01:50'},passed=2)
  self.assertTrue(b.snapshot()['can_resume']);self.assertEqual(b.start()['reason'],'resume_requires_click');self.assertIsNone(b.thread)
 def test_expired_record_auto_open_does_not_launch_new_task(self):
  b=Bridge(ROOT,self.data,APP);b.update(phase='error',action='open-app',metrics={'distance_km':.3},resume_allowed=False)
  self.assertEqual(b.start()['reason'],'existing_record_needs_review');self.assertIsNone(b.thread);self.assertFalse(b.snapshot()['can_resume'])
 def test_cancelled_resume_remains_resumable_without_new_record(self):
  b=Bridge(ROOT,self.data,APP);b.update(phase='paused',action='open-app',metrics={'distance_km':.3,'elapsed':'00:01:50'},passed=2)
  class CancelledRunner:
   def __init__(self,*args):self.start_requested=False;self.motion=None;self.resume_state=None
   def run(self):raise InterruptedError('停止恢复')
  with patch.object(b,'environment',return_value={'python':True}),patch.object(runner_engine,'Runner',CancelledRunner):
   self.assertTrue(b.start(resume=True)['started']);b.thread.join(timeout=5)
  self.assertEqual(b.state['phase'],'paused');self.assertTrue(b.snapshot()['can_resume']);self.assertEqual(b.state['passed'],2)
 def test_pause_from_helper_brings_original_forward_and_really_pauses(self):
  r=self.resume_fixture();r.started=True
  class BackgroundDevice(ResumeDevice):
   def __init__(self,gps):super().__init__(gps);self.stage='active';self.foreground=False
   def activity(self):return ACTIVE if self.foreground else 'local.xbud.runner/.MainActivity'
   def adb(self,*args,**kwargs):
    if 'am' in args and 'start' in args:self.foreground=True
    return super().adb(*args,**kwargs)
  r.m=BackgroundDevice(r.profile['seed_wgs84'])
  with patch('runner_engine.time.sleep'):r.pause()
  self.assertEqual(r.m.stage,'paused');self.assertTrue(r.m.foreground);self.assertFalse(any(cmd[-3:]==('tap','450','1421') for cmd in r.m.commands))
 def test_resume_is_blocked_for_pending_saved_result(self):
  b=Bridge(ROOT,self.data,APP);b.update(phase='paused',action='open-app',metrics={'distance_km':.3});(self.data/'pending-result.json').write_text('{}')
  self.assertFalse(b.snapshot()['can_resume']);self.assertEqual(b.start(resume=True)['reason'],'pending_result');self.assertIsNone(b.thread)
 def test_environment_check_keeps_latest_paused_progress_after_running(self):
  b=Bridge(ROOT,self.data,APP);b.update(phase='paused',title='任务暂停',detail='可继续',action='open-app',metrics={'distance_km':.5,'elapsed':'00:02:40'},passed=3)
  with patch.object(b,'environment',return_value={'python':True}),patch.object(b.m,'adb',return_value=b'ActivityRecord RunAdvancedActivity'):
   b.check();b.thread.join(timeout=5)
  state=b.snapshot();self.assertEqual(state['passed'],3);self.assertEqual(state['metrics']['distance_km'],.5);self.assertTrue(state['can_resume'])
 def test_resume_endpoint_only_requests_existing_record(self):
  import http.client
  b=Bridge(ROOT,self.data,APP);server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(b));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  try:
   with patch.object(b,'start',return_value={'started':True}) as start:
    c=http.client.HTTPConnection('127.0.0.1',server.server_port);c.request('POST','/resume',body=b'{}',headers={'X-Xbud-Token':b.token});r=c.getresponse();self.assertEqual(r.status,200);r.read();c.close();start.assert_called_once_with(resume=True)
  finally:server.shutdown();server.server_close()
 def test_same_day_manual_runs_are_not_limited_to_one(self):
  result={'date':datetime.now().date().isoformat(),'metrics':{},'count_before':3,'count_after':4};(self.data/'last-result.json').write_text(json.dumps(result));b=Bridge(ROOT,self.data,APP);calls=[]
  class DryRunner:
   def __init__(self,*args):self.start_requested=False;self.motion=None;self.resume_state=None
   def run(self):calls.append(1)
  with patch.object(b,'environment',return_value={'python':True}),patch.object(runner_engine,'Runner',DryRunner):
   for _ in range(4):self.assertTrue(b.start()['started']);b.thread.join(timeout=5)
  self.assertEqual(len(calls),4)
 def test_explicit_new_attempt_preserves_unverified_record_in_archive(self):
  pending={'date':datetime.now().date().isoformat(),'metrics':{'distance_km':1.13},'status':'awaiting_save_confirmation'};text=json.dumps(pending);(self.data/'pending-result.json').write_text(text);(self.data/'active-run.json').write_text('{"before_count":4}')
  b=Bridge(ROOT,self.data,APP)
  class DryRunner:
   def __init__(self,*args):self.start_requested=False;self.motion=None;self.resume_state=None
   def run(self):pass
  with patch.object(b.m,'adb',return_value=b'ActivityRecord MainActivity'),patch.object(b,'environment',return_value={'python':True}),patch.object(runner_engine,'Runner',DryRunner):
   self.assertTrue(b.start(new_attempt=True)['started']);b.thread.join(timeout=5)
  folders=list((self.data/'unverified-runs').iterdir());self.assertEqual(len(folders),1);self.assertEqual((folders[0]/'pending-result.json').read_text(),text);self.assertEqual(json.loads((folders[0]/'active-run.json').read_text())['before_count'],4);self.assertFalse((self.data/'pending-result.json').exists());self.assertFalse((self.data/'last-result.json').exists());self.assertTrue(json.loads((folders[0]/'review.json').read_text())['not_marked_as_successful'])
 def test_repeat_with_unfinished_original_does_not_archive_or_start(self):
  (self.data/'pending-result.json').write_text('{}');b=Bridge(ROOT,self.data,APP)
  with patch.object(b.m,'adb',return_value=b'ActivityRecord RunAdvancedActivity'):
   self.assertEqual(b.start(new_attempt=True)['reason'],'existing_record')
  self.assertTrue((self.data/'pending-result.json').exists());self.assertFalse((self.data/'unverified-runs').exists());self.assertIsNone(b.thread)
 def test_automatic_open_cannot_archive_pending_record(self):
  (self.data/'pending-result.json').write_text('{}');b=Bridge(ROOT,self.data,APP)
  self.assertEqual(b.start(automatic=True,new_attempt=True)['reason'],'pending_result');self.assertTrue((self.data/'pending-result.json').exists());self.assertIsNone(b.thread)
 def test_same_day_previous_success_does_not_hide_paused_repeat(self):
  today=datetime.now().date().isoformat();(self.data/'last-result.json').write_text(json.dumps({'date':today,'metrics':{},'count_before':3,'count_after':4}));(self.data/'state.json').write_text(json.dumps({'phase':'paused','action':'open-app','metrics':{'distance_km':.3,'elapsed':'00:01:50'},'passed':2}))
  b=Bridge(ROOT,self.data,APP);self.assertEqual(b.state['phase'],'paused');self.assertTrue(b.snapshot()['can_resume']);self.assertEqual(b.start(automatic=True)['reason'],'resume_requires_click');self.assertEqual(b.state['passed'],2)
 def test_repeat_endpoint_distinguishes_manual_and_automatic_requests(self):
  import http.client
  b=Bridge(ROOT,self.data,APP);server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(b));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  try:
   with patch.object(b,'start',return_value={'started':True}) as start:
    c=http.client.HTTPConnection('127.0.0.1',server.server_port);c.request('POST','/start',body=b'{"new_attempt":true,"automatic":false}',headers={'X-Xbud-Token':b.token});r=c.getresponse();self.assertEqual(r.status,200);r.read();c.close();start.assert_called_once_with(force=False,automatic=False,new_attempt=True)
  finally:server.shutdown();server.server_close()
 def test_api_requires_token_and_has_no_shell_endpoint(self):
  import http.client
  b=Bridge(ROOT,self.data,APP);server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(b));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  try:
   connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3);connection.request('GET','/state');response=connection.getresponse();self.assertEqual(response.status,401);response.read();connection.close()
   connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3);connection.request('POST','/exec',body=b'{}',headers={'X-Xbud-Token':b.token});response=connection.getresponse();self.assertEqual(response.status,404);response.read();connection.close()
  finally:server.shutdown();server.server_close()
 def test_recorded_real_frames_identify_all_five_and_completed_map(self):
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'));ocr=OCR(APP/'ocr_worker.ps1');folder=CORE/'validation'
  cases=[('qualified-run-start-settled-screen.png','西3号点'),('qualified-run-progress-2-screen.png','西5号点'),('qualified-run-progress-4-screen.png','操场1'),('qualified-run-progress-5-screen.png','操场5'),('qualified-next-point-5-screen.png','操场4')]
  try:
   for file,name in cases:
    value=read_checkpoint(Image.open(folder/file),ocr,profile,self.data);self.assertEqual(value['name'],name,(file,value))
   value=read_checkpoint(Image.open(folder/'qualified-five-checkpoints-screen.png'),ocr,profile,self.data);self.assertTrue(value['all_passed']);self.assertEqual(value['passed'],5)
  finally:ocr.close()
 def test_auth_lock_and_totp_unlock_with_31_day_lease(self):
  import http.client,subprocess
  import totp_admin_gen
  secret_file=APP/'build/totp_secret.json'
  if not secret_file.exists():self.skipTest('build/totp_secret.json missing')
  with patch.object(subprocess,'run',side_effect=AssertionError('must run auth in-process without external exe')):
   b=Bridge(ROOT,self.data,APP,auth_enforced=True)
   snap=b.snapshot();self.assertEqual(snap['phase'],'locked');self.assertTrue(snap['auth_required']);self.assertFalse(snap['can_resume']);self.assertFalse(snap['can_rerun'])
   self.assertEqual(b.start(),{'started':False,'reason':'auth_required'})
   server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(b));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   try:
    c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    c.request('POST','/unlock',body=json.dumps({'code':'000000'}).encode(),headers={'X-Xbud-Token':b.token,'Content-Type':'application/json'})
    r=c.getresponse();self.assertEqual(r.status,400);r.read();c.close()
    secret_hex=json.loads(secret_file.read_text(encoding='utf8'))['secret_hex']
    code=totp_admin_gen.totp_code(bytes.fromhex(secret_hex))
    c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    c.request('POST','/unlock',body=json.dumps({'code':code}).encode(),headers={'X-Xbud-Token':b.token,'Content-Type':'application/json'})
    r=c.getresponse();self.assertEqual(r.status,200);res=json.loads(r.read().decode('utf8'));c.close()
    self.assertTrue(res['unlocked']);self.assertEqual(res['remaining_days'],31)
    c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    c.request('GET','/state',headers={'X-Xbud-Token':b.token})
    r=c.getresponse();self.assertEqual(r.status,200);st=json.loads(r.read().decode('utf8'));c.close()
    self.assertFalse(st['auth_required']);self.assertEqual(st['auth_remaining_days'],31);self.assertNotEqual(st['phase'],'locked')
   finally:server.shutdown();server.server_close()
 def test_dynamic_mumu_root_propagates_to_mumu_bridge(self):
  custom_mumu=self.data/'custom-mumu';(custom_mumu/'nx_main').mkdir(parents=True);(custom_mumu/'shell').mkdir(parents=True)
  (custom_mumu/'nx_main/mumu-cli.exe').write_bytes(b'');(custom_mumu/'shell/adb.exe').write_bytes(b'')
  (self.data/'config.json').write_text(json.dumps({'root':str(self.data),'mumu_root':str(custom_mumu)}),encoding='utf8')
  b=Bridge(ROOT,self.data,APP)
  self.assertEqual(b.m.mumu_root,custom_mumu)
  self.assertEqual(b.m.cli_exe,custom_mumu/'nx_main/mumu-cli.exe')
  self.assertEqual(b.m.adb_exe,custom_mumu/'shell/adb.exe')
 def test_mumu_screen_size_parses_override_and_physical_size(self):
  from mumu_bridge import MuMu
  m=MuMu()
  def adb_disp(*args,**kw):
   if args==('shell','dumpsys','window','displays'):return b'init=1600x900 cur=900x1600 app=900x1600\n'
   return b'Physical size: 1600x900\n'
  with patch.object(m,'adb',side_effect=adb_disp):
   self.assertEqual(m.screen_size(),(900,1600))
  with patch.object(m,'adb',return_value=b'Physical size: 720x1280\nOverride size: 1080x1920\n'):
   self.assertEqual(m.screen_size(),(1080,1920))
  with patch.object(m,'adb',return_value=b'Physical size: 720x1280\n'):
   self.assertEqual(m.screen_size(),(720,1280))
  with patch.object(m,'adb',return_value=b'unknown'):
   self.assertEqual(m.screen_size(),(900,1600))
 def test_prepare_supports_non_900x1600_ui_node_and_scaled_fallback(self):
  from runner_engine import PREP
  class MultiResDevice:
   def __init__(self,size,with_text=True):
    self.size=size;self.with_text=with_text;self.stage='home';self.granted=[];self.taps=[];self.gps_pt=None
   def screen_size(self):return self.size
   def grant_permissions(self,pkg,perms):self.granted.append((pkg,tuple(perms)))
   def activity(self):return {'home':HOME,'prep':PREP,'active':ACTIVE}[self.stage]
   def location(self,pt):self.gps_pt=pt
   def wait_gps(self,pt,timeout=15):return pt
   def screenshot(self,path=None):
    im=Image.new('RGB',self.size,'white')
    if path:im.save(path)
    return im
   def adb(self,*args,**kw):
    if args==('get-state',):return b'device'
    if args[:3]==('shell','input','tap'):
     x,y=int(args[3]),int(args[4]);self.taps.append((x,y))
     if self.stage=='home':self.stage='prep'
     elif self.stage=='prep' and y>int(self.size[1]*0.75):self.stage='active'
    return b''
   def read_ui(self,full=False):
    if self.stage=='home':
     nodes=[{'id':'tvDistance','text':'3','bounds':[10,10,50,50]}]
     if self.with_text:nodes.append({'text':'开始跑步','bounds':[400,1700,680,1820]})
     return {'package':'run.xbud.android','nodes':nodes}
    if self.stage=='prep':
     nodes=[{'text':'学分跑','bounds':[400,40,620,100]}] if self.with_text else [{'text':'学分跑'}]
     if self.with_text:nodes.append({'text':'开始运动','bounds':[380,1600,700,1720]})
     return {'package':'run.xbud.android','nodes':nodes}
    return {'package':'run.xbud.android','nodes':[]}
  events=[]
  r=Runner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=MultiResDevice((1080,1920),with_text=True);r.wait=lambda s:None
  with patch.object(runner_engine,'read_checkpoint',return_value={'name':'西3号点','observed_name':'西3号点','all_passed':False,'passed':0,'reason':'known'}):
   r.prepare()
  self.assertEqual(r.m.granted[0][0],'run.xbud.android')
  self.assertEqual(r.m.taps,[(540,1760),(510,70),(540,1660)])
  if r.ocr:r.ocr.close()
  r2=Runner(APP,self.data,lambda **v:events.append(v),threading.Event());r2.m=MultiResDevice((720,1280),with_text=False);r2.wait=lambda s:None
  with patch.object(runner_engine,'read_checkpoint',return_value={'name':'西3号点','observed_name':'西3号点','all_passed':False,'passed':0,'reason':'known'}):
   r2.prepare()
  self.assertEqual(r2.m.taps,[(360,1206),(430,56),(360,1137)])
  if r2.ocr:r2.ocr.close()
 def test_prepare_handles_permission_dialog_and_reports_diagnostic_on_failure(self):
  from runner_engine import PREP
  class PermDevice:
   def __init__(self,fail_prep=False):
    self.fail_prep=fail_prep;self.stage='home';self.taps=[];self.perm_done=False
   def screen_size(self):return (720,1280)
   def grant_permissions(self,pkg,perms):pass
   def activity(self):
    if self.stage=='perm':return 'com.android.permissioncontroller/.permission.ui.GrantPermissionsActivity'
    return {'home':HOME,'prep':PREP,'active':ACTIVE}[self.stage]
   def location(self,pt):pass
   def wait_gps(self,pt,timeout=15):return pt
   def screenshot(self,path=None):
    im=Image.new('RGB',(720,1280),'white')
    if path:im.save(path)
    return im
   def adb(self,*args,**kw):
    if args==('get-state',):return b'device'
    if args[:3]==('shell','input','tap'):
     x,y=int(args[3]),int(args[4]);self.taps.append((x,y))
     if self.stage=='home' and not self.fail_prep:self.stage='perm' if not self.perm_done else 'prep'
     elif self.stage=='perm':self.perm_done=True;self.stage='prep'
     elif self.stage=='prep' and y>900:self.stage='active'
    return b''
   def read_ui(self,full=False):
    if self.stage=='perm':return {'package':'com.android.permissioncontroller','nodes':[{'text':'仅在使用中允许','bounds':[120,800,600,880]}]}
    if self.stage=='home':return {'package':'run.xbud.android','nodes':[{'id':'tvDistance','text':'2','bounds':[10,10,50,50]}]}
    if self.stage=='prep':return {'package':'run.xbud.android','nodes':[{'text':'学分跑','bounds':[320,40,500,80]},{'text':'开始跑步','bounds':[200,1080,520,1180]}]}
    return {'package':'run.xbud.android','nodes':[]}
  events=[]
  r=Runner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=PermDevice(fail_prep=False);r.wait=lambda s:None
  with patch.object(runner_engine,'read_checkpoint',return_value={'name':'西3号点','observed_name':'西3号点','all_passed':False,'passed':0,'reason':'known'}):
   r.prepare()
  self.assertTrue(r.m.perm_done);self.assertEqual(r.m.stage,'active')
  if r.ocr:r.ocr.close()
  r_fail=Runner(APP,self.data,lambda **v:events.append(v),threading.Event());r_fail.m=PermDevice(fail_prep=True);r_fail.wait=lambda s:None
  with patch.object(runner_engine.time,'monotonic',side_effect=[0,0,0,1,2,3,4,5,6,7,8]):
   with self.assertRaisesRegex(RuntimeError,'无法打开运动准备页.*720×1280'):r_fail.prepare()
 def test_prepare_clicks_exact_ids_dialog_sport_run_and_tablet_window_bounds(self):
  from runner_engine import PREP
  class TabletDevice:
   def __init__(self,start_stage='home'):
    self.stage=start_stage;self.taps=[];self.sport_dialog=False
   def screen_size(self):return (1600,900)
   def grant_permissions(self,pkg,perms):pass
   def activity(self):return {'home':HOME,'prep':PREP,'active':ACTIVE}[self.stage]
   def location(self,pt):pass
   def wait_gps(self,pt,timeout=15):return pt
   def screenshot(self,path=None):
    im=Image.new('RGB',(1600,900),'white')
    if path:im.save(path)
    return im
   def adb(self,*args,**kw):
    if args==('get-state',):return b'device'
    if args[:3]==('shell','input','tap'):
     x,y=int(args[3]),int(args[4]);self.taps.append((x,y))
     if self.stage=='home' and not self.sport_dialog and (x,y)==(800,840):self.sport_dialog=True
     elif self.stage=='home' and self.sport_dialog and (x,y)==(950,480):self.sport_dialog=False;self.stage='prep'
     elif self.stage=='prep' and (x,y)==(800,800):self.stage='active'
    return b''
   def read_ui(self,full=False):
    root={'id':'main_content','text':'','bounds':[350,0,1250,900]}
    if self.stage=='home':
     nodes=[root,{'id':'tvDistance','text':'1','bounds':[400,120,460,150]},{'id':'btnMiddle','text':'','bounds':[740,800,860,880]}]
     if self.sport_dialog:nodes.append({'id':'btnScore','text':'学分跑','bounds':[880,440,1020,520]})
     return {'package':'run.xbud.android','nodes':nodes}
    if self.stage=='prep':
     return {'package':'run.xbud.android','nodes':[root,{'id':'tvScore','text':'学分跑','bounds':[820,40,940,80]},{'id':'btnStart','text':'','bounds':[720,760,880,840]}]}
    return {'package':'run.xbud.android','nodes':[root]}
  events=[]
  r=Runner(APP,self.data,lambda **v:events.append(v),threading.Event());r.m=TabletDevice('home');r.wait=lambda s:None
  with patch.object(runner_engine,'read_checkpoint',return_value={'name':'西3号点','observed_name':'西3号点','all_passed':False,'passed':0,'reason':'known'}):
   r.prepare()
  self.assertEqual(r.m.taps,[(800,840),(950,480),(880,60),(800,800)])
  self.assertEqual(r._window_bounds,(350,0,1250,900))
  if r.ocr:r.ocr.close()
  r_prep=Runner(APP,self.data,lambda **v:events.append(v),threading.Event());r_prep.m=TabletDevice('prep');r_prep.wait=lambda s:None
  with self.assertRaisesRegex(RuntimeError,'请返回小步点首页后重新开始'):r_prep.prepare()
 def test_auth_core_dpapi_interop_with_dotnet_and_edge_cases(self):
  import contextlib,io
  import auth_core,codec_tool,totp_admin_gen
  secret_file=APP/'build/totp_secret.json'
  if not secret_file.exists():self.skipTest('build/totp_secret.json missing')
  code=totp_admin_gen.totp_code(bytes.fromhex(json.loads(secret_file.read_text(encoding='utf8'))['secret_hex']))
  py_dir=self.data/'py-dpapi'
  res=auth_core.verify_and_activate(py_dir,code)
  self.assertTrue(res['verified']);self.assertEqual(res['remaining_days'],31)
  buf=io.StringIO()
  with contextlib.redirect_stdout(buf):codec_tool.cmd_decrypt_auth(py_dir/'auth-state.dat')
  dec=json.loads(buf.getvalue())
  self.assertEqual(dec['machine'],auth_core._machine_name())
  self.assertFalse(dec['expired'])
  dn_dir=self.data/'dotnet-dpapi'
  buf2=io.StringIO()
  with contextlib.redirect_stdout(buf2):codec_tool.cmd_encrypt_auth(dn_dir,31,None)
  st=auth_core.get_status(dn_dir)
  self.assertTrue(st['authorized']);self.assertEqual(st['remaining_days'],31);self.assertEqual(st['reason'],'ok')
  now=auth_core.now_utc()
  state_file=py_dir/'auth-state.dat'
  auth_core.write_protected_state(state_file,auth_core._machine_name(),now-3000000,now-10,now-20)
  self.assertEqual(auth_core.get_status(py_dir)['reason'],'expired')
  auth_core.write_protected_state(state_file,auth_core._machine_name(),now+500,now+auth_core.LEASE_SECONDS,now+500)
  self.assertEqual(auth_core.get_status(py_dir)['reason'],'clock_rollback')
  auth_core.write_protected_state(state_file,'OTHER-MACHINE-XYZ',now,now+auth_core.LEASE_SECONDS,now)
  self.assertEqual(auth_core.get_status(py_dir)['reason'],'machine_mismatch')
 def test_calibrate_zooms_out_and_preserves_constant_zoom_for_distant_checkpoint(self):
  from PIL import ImageDraw
  from checkpoint_calibration import calibrate,load_points
  from campus_vision import east_north,offset_point
  from mumu_bridge import distance
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'))
  load_points(APP,self.data,profile)
  origin=profile['seed_wgs84']
  true_target=offset_point(origin,320,40)
  class ZoomDevice:
   def __init__(self):
    self.fix=origin;self.zoom_level=0;self.pan_x=0;self.zoom_calls=[];self.taps=[];self.taps_after_zoom=[];self.history=[]
   def gps(self):return self.fix
   def location(self,p):self.fix=p;self.history.append(p)
   def wait_gps(self,p,timeout=15):return p
   def screen_size(self):return (900,1600)
   def zoom_out(self,require_prep=True,delay=1.5):
    self.zoom_calls.append(require_prep);self.zoom_level+=1
   def adb(self,*args,**kw):
    if args[:3]==('shell','input','tap'):
     pt=(int(args[3]),int(args[4]));self.taps.append(pt)
     if self.zoom_calls:self.taps_after_zoom.append(pt)
     self.zoom_level=0;self.pan_x=0
    elif args[:3]==('shell','input','swipe'):
     self.pan_x+=int(args[5])-int(args[3])
    return b''
   def screenshot(self,path=None):
    im=Image.new('RGB',(900,1600),'white')
    draw=ImageDraw.Draw(im)
    px_per_m=3.0 if self.zoom_level==0 else 1.5
    e_m,n_m=east_north(self.fix,true_target)
    # Place current GPS near left margin (x=135 -> 15%, testing <0.18 detection) when zoomed out
    cx=450+self.pan_x if self.zoom_level==0 else 135+self.pan_x
    cy=800
    tx=int(round(cx+e_m*px_per_m));ty=int(round(cy-n_m*px_per_m))
    draw.ellipse([cx-17,cy-17,cx+17,cy+17],fill=(255,255,255))
    draw.ellipse([cx-11,cy-11,cx+11,cy+11],fill=(15,15,15))
    if 20<=tx<=880 and 150<=ty<=1250:
     draw.rectangle([tx-15,ty-45,tx+15,ty],fill=(250,200,40))
     draw.rectangle([tx-8,ty-38,tx+8,ty-20],fill=(40,175,115))
    if path:im.save(path)
    return im
  m=ZoomDevice()
  with patch('checkpoint_calibration.read_checkpoint',return_value={'observed_name':'西4号点'}):
   proof=calibrate(m,'西4号点',profile,None,self.data/'zoom-cal',lambda:None,lambda s:None,lambda:None,preparation=False)
  self.assertEqual(m.zoom_calls,[False])
  self.assertEqual(len(m.taps_after_zoom),1)
  self.assertLess(proof['spread_m'],1.0)
  self.assertLess(proof['independent_error_m'],1.0)
  self.assertLess(distance(proof['coordinate'],true_target),1.5)
  self.assertEqual(m.history[-1],origin)
 def test_recover_viewport_zooms_out_when_pans_miss_distant_target(self):
  from vision_runner import recover_viewport
  profile=json.loads((APP/'assets/school-profile.json').read_text(encoding='utf8'))
  class ZoomViewDevice:
   def __init__(self):
    self.zoom_level=0;self.commands=[];self.zoom_calls=[]
   def screen_size(self):return (900,1600)
   def adb(self,*args,**kw):
    self.commands.append(args)
    if args[:3]==('shell','input','tap'):self.zoom_level=0
    return b''
   def zoom_out(self,require_prep=True,delay=1.5):
    self.zoom_calls.append(require_prep);self.zoom_level+=1
   def screenshot(self,path=None):
    im=Image.new('RGB',(900,1600),'white')
    if path:im.save(path)
    return im
   def location(self,p):raise AssertionError('Viewport recovery must not change GPS')
   def shake(self):raise AssertionError('Viewport recovery must not add steps')
  m=ZoomViewDevice()
  def fake_read(frame,ocr,prof,folder):
   if m.zoom_level>=1:return {'name':'西4号点','observed_name':'西4号点','all_passed':False,'passed':2}
   return {'name':None,'observed_name':None,'all_passed':False,'passed':2}
  with patch('vision_runner.read_checkpoint',side_effect=fake_read):
   value=recover_viewport(m,None,profile,self.data/'zoom-vp',lambda:None,lambda s:None,lambda:None)
  self.assertEqual(value['name'],'西4号点')
  self.assertEqual(m.zoom_calls,[False])
  self.assertEqual(sum('swipe' in c for c in m.commands),6)
 def test_mumu_ensure_connected_recovers_stale_offline_and_discovers_dynamic_port(self):
  from mumu_bridge import MuMu
  import mumu_bridge
  mumu_dir=self.data/'mock-mumu';(mumu_dir/'nx_main').mkdir(parents=True)
  (mumu_dir/'nx_main/adb.exe').write_bytes(b'');(mumu_dir/'nx_main/mumu-cli.exe').write_bytes(b'')
  with patch.object(mumu_bridge.time,'sleep'):
   # Case 1: stale offline device recovered by disconnect + connect
   m1=MuMu(mumu_root=mumu_dir);calls1=[];online1=[False]
   def run1(args,timeout=15):
    cmd=[str(a) for a in args];calls1.append(cmd)
    if cmd[-1]=='devices':return b'List of devices attached\n127.0.0.1:16384\toffline\n'
    if cmd[-2:]==['info','all'] or 'info' in cmd:return b'{"0":{"index":"0","is_android_started":true,"is_process_started":true}}'
    if 'disconnect' in cmd:return b'disconnected 127.0.0.1:16384'
    if 'connect' in cmd:online1[0]=True;return b'connected to 127.0.0.1:16384'
    if 'get-state' in cmd:
     if online1[0]:return b'device\n'
     raise RuntimeError('Command failed (1): error: device offline')
    return b''
   with patch.object(m1,'_run',side_effect=run1):
    self.assertEqual(m1.ensure_connected(),'127.0.0.1:16384')
   self.assertTrue(any('disconnect' in c and '127.0.0.1:16384' in c for c in calls1))
   # Case 2: secondary VM running on dynamic adb_port 16416
   m2=MuMu(mumu_root=mumu_dir);online2=set()
   def run2(args,timeout=15):
    cmd=[str(a) for a in args]
    if cmd[-1]=='devices':return b'List of devices attached\n'
    if 'info' in cmd:return json.dumps({'0':{'index':'0','is_android_started':False,'is_process_started':False},'1':{'index':'1','is_android_started':True,'is_process_started':True,'adb_port':16416}}).encode()
    if 'connect' in cmd and cmd[-1]=='127.0.0.1:16416':online2.add('127.0.0.1:16416');return b'connected'
    if 'get-state' in cmd and '-s' in cmd:
     ser=cmd[cmd.index('-s')+1]
     if ser in online2:return b'device\n'
     raise RuntimeError("Command failed (1): error: device not found")
    return b''
   with patch.object(m2,'_run',side_effect=run2):
    self.assertEqual(m2.ensure_connected(),'127.0.0.1:16416')
   self.assertEqual(m2.vm,1);self.assertEqual(m2.serial,'127.0.0.1:16416')
   # Case 3: kill-server fallback when connect initially fails
   m3=MuMu(mumu_root=mumu_dir);killed=[False];online3=[False];calls3=[]
   def run3(args,timeout=15):
    cmd=[str(a) for a in args];calls3.append(cmd)
    if cmd[-1]=='devices':return b'List of devices attached\n127.0.0.1:16384\toffline\n'
    if 'info' in cmd:return b'{}'
    if 'kill-server' in cmd:killed[0]=True;return b''
    if 'connect' in cmd and killed[0]:online3[0]=True;return b'connected'
    if 'get-state' in cmd:
     if online3[0]:return b'device\n'
     raise RuntimeError('error: device offline')
    return b''
   with patch.object(m3,'_run',side_effect=run3):
    self.assertEqual(m3.ensure_connected(),'127.0.0.1:16384')
   self.assertTrue(any('kill-server' in c for c in calls3))
   # Case 4: Runner created with Bridge.m inherits vm/serial without keyword-arg breakage on mocks
   b=Bridge(ROOT,self.data,APP,mumu_root=str(mumu_dir))
   b.m.vm=2;b.m.serial='127.0.0.1:16448'
   r=Runner(APP,self.data,lambda **kw:None,threading.Event(),'shgs-jiading')
   r.m=b.m
   self.assertIs(r.m,b.m);self.assertEqual(r.m.serial,'127.0.0.1:16448')

if __name__=='__main__':unittest.main(verbosity=2)
