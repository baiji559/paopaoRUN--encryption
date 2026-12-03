"""Offline campus and rule-boundary tests. Does not connect to an emulator."""
import sys, json, tempfile, threading, unittest, http.client
from pathlib import Path
from unittest.mock import patch, Mock
APP=Path(__file__).parent
ROOT=APP.parents[1]
sys.path[:0]=[str(APP),str(ROOT/'work/mumu')]
from campus_profiles import load_profile, matches_record, selected_campus, record_dir, require_route
from bridge_server import Bridge, make_handler
from runner_engine import Runner, meets_rules, qualified
from checkpoint_calibration import load_points, catalog
from vision_runner import read_checkpoint
from http.server import ThreadingHTTPServer
from PIL import Image

class CampusTests(unittest.TestCase):
 def setUp(self):
  (ROOT/'temp').mkdir(exist_ok=True)
  self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'temp');self.data=Path(self.tmp.name)
  self.north=load_profile(APP,'shmcvc-north');self.legacy=load_profile(APP,'shgs-jiading')
 def tearDown(self):self.tmp.cleanup()
 def bridge(self):return Bridge(ROOT,self.data,APP,auth_enforced=False)
 def test_exact_user_rule_boundaries(self):
  for pace in (3.5,10.0):
   for cadence in (50,300):self.assertTrue(meets_rules({'distance_km':2.,'pace_min':pace,'cadence':cadence},self.north))
 def test_invalid_distance_pace_and_cadence_rejected(self):
  good={'distance_km':2.1,'pace_min':5.,'cadence':120}
  for key,bad in [('distance_km',1.999),('pace_min',3.49),('pace_min',10.001),('cadence',49),('cadence',301)]:
   with self.subTest(key=key,bad=bad):self.assertFalse(meets_rules({**good,key:bad},self.north))
  self.assertTrue(qualified(good,self.north))
 def test_fresh_default_and_upgrade_keep_separate_campus(self):
  self.assertEqual(selected_campus(APP,self.data),'shmcvc-north')
  (self.data/'last-result.json').write_text('{}')
  self.assertEqual(selected_campus(APP,self.data),'shgs-jiading')
 def test_north_has_five_own_names_and_no_jiading_gps(self):
  self.assertEqual(len(self.north['checkpoints']),5)
  self.assertEqual(set(catalog(APP,self.north)['points']),set(self.north['checkpoints']))
  self.assertNotEqual(self.north['seed_wgs84'],self.legacy['seed_wgs84'])
  self.assertNotEqual(self.north['graph_asset'],self.legacy['graph_asset'])
  self.assertEqual(self.north['open_hour'],None)
 def test_incomplete_profile_rejected_before_device_creation(self):
  with patch('runner_engine.load_profile',return_value={**self.north,'route_ready':False,'setup_message':'缺少校准资料'}),patch('runner_engine.MuMu',side_effect=AssertionError('must not create device')):
   with self.assertRaisesRegex(RuntimeError,'缺少'):Runner(APP,self.data,lambda **v:None,threading.Event(),'shmcvc-north')
 def test_start_resume_and_auto_block_without_movement(self):
  b=self.bridge();b.profile={**b.profile,'route_ready':False}
  with patch.object(b,'environment',side_effect=AssertionError('must not prepare emulator')):
   for options in ({},{'resume':True},{'automatic':True},{'new_attempt':True}):
    self.assertEqual(b.start(**options)['reason'],'campus_setup_required')
  self.assertIsNone(b.thread);self.assertFalse((b.record_data/'active-run.json').exists())
 def test_north_state_shows_exact_school_rules_and_setup(self):
  b=self.bridge();s=b.snapshot()
  self.assertEqual(s['phase'],'idle');self.assertEqual(s['campus_id'],'shmcvc-north')
  self.assertIn('北校区',s['school']);self.assertIn('50–300',s['rules_summary']);self.assertTrue(s['profile_ready'])
  self.assertEqual(len(s['campuses']),2);self.assertFalse(s['can_resume'])
 def test_switch_preserves_each_campus_files_and_connection(self):
  b=self.bridge();token=b.token
  b.update(detail='北校区记录')
  north_state=b.record_data/'state.json';north_bytes=north_state.read_bytes()
  with patch.object(b.m,'adb',return_value=b''):
   b.select_campus('shgs-jiading');b.update(detail='嘉定校区记录')
   self.assertEqual(north_state.read_bytes(),north_bytes)
   b.select_campus('shmcvc-north')
  self.assertEqual(b.token,token);self.assertEqual(b.record_data,record_dir(self.data,'shmcvc-north'))
  self.assertNotIn('嘉定校区记录',''.join(b.snapshot()['logs']))
 def test_switch_blocked_by_active_original_record(self):
  b=self.bridge()
  with patch.object(b.m,'adb',return_value=b'ActivityRecord RunAdvancedActivity'):
   with self.assertRaisesRegex(ValueError,'仍有运动记录'):b.select_campus('shgs-jiading')
  self.assertEqual(b.campus_id,'shmcvc-north');self.assertFalse((self.data/'selected-campus.json').exists())
 def test_switch_blocked_while_worker_alive(self):
  b=self.bridge();b.thread=Mock();b.thread.is_alive.return_value=True
  with self.assertRaisesRegex(ValueError,'正在进行'):b.select_campus('shgs-jiading')
 def test_failed_device_check_cannot_abandon_saved_run(self):
  b=self.bridge();(self.data/'active-run.json').write_text('{}')
  with patch.object(b.m,'adb',side_effect=RuntimeError('offline')):
   with self.assertRaisesRegex(ValueError,'无法核对'):b.select_campus('shgs-jiading')
 def test_legacy_identity_never_matches_north(self):
  for record in ({},{'school':self.legacy['school']},{'campus_id':'shgs-jiading','school':self.legacy['school']}):
   self.assertFalse(matches_record(record,self.north));self.assertTrue(matches_record(record,self.legacy))
  self.assertFalse(matches_record({'campus_id':'shmcvc-north','school':self.legacy['school']},self.north))
 def test_cross_campus_calibration_cache_is_not_loaded(self):
  wrong={'campus_id':'shgs-jiading','school':self.north['school'],'app_version':self.north['version'],'points':{'操场1':{'verified_name':'操场1','spread_m':0.,'independent_error_m':0.,'coordinate':self.legacy['seed_wgs84']}}}
  (self.data/'calibrated-checkpoints.json').write_text(json.dumps(wrong),encoding='utf8')
  before=dict(self.north['checkpoints']);load_points(APP,self.data,self.north);self.assertEqual(self.north['checkpoints'],before)
 def test_same_name_catalog_cache_requires_matching_campus_identity(self):
  profile=load_profile(APP,'shgs-jiading');old=dict(profile['checkpoints']['操场1'])
  wrong={'campus_id':'shmcvc-north','school':profile['school'],'app_version':profile['version'],'points':{'操场1':{'verified_name':'操场1','spread_m':0.,'independent_error_m':0.,'coordinate':profile['seed_wgs84']}}}
  (self.data/'calibrated-checkpoints.json').write_text(json.dumps(wrong),encoding='utf8')
  load_points(APP,self.data,profile);self.assertEqual(profile['checkpoints']['操场1'],old)
 def test_completed_map_count_comes_from_selected_profile(self):
  profile={**self.legacy,'required_checkpoints':6}
  frame=Image.new('RGB',(900,1600),'white')
  with patch('vision_runner.passed_markers',return_value=[{}]*5):
   self.assertFalse(read_checkpoint(frame,None,profile,self.data)['all_passed'])
  with patch('vision_runner.passed_markers',return_value=[{}]*6):
   self.assertTrue(read_checkpoint(frame,None,profile,self.data)['all_passed'])
 def test_unknown_campus_cannot_write_selection_or_escape_directory(self):
  b=self.bridge()
  for bad in ('../../elsewhere','south',''):
   with self.assertRaises(ValueError):b.select_campus(bad)
  self.assertFalse((self.data/'selected-campus.json').exists())
 def test_campus_endpoint_requires_existing_connection_token(self):
  b=self.bridge();server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(b));worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
  try:
   body=json.dumps({'campus_id':'shgs-jiading'})
   with patch.object(b.m,'adb',return_value=b''):
    for token,code in (('',401),(b.token,200)):
     c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
     c.request('POST','/campus',body,{'X-Xbud-Token':token});r=c.getresponse();self.assertEqual(r.status,code);r.read();c.close()
   self.assertEqual(b.campus_id,'shgs-jiading')
  finally:server.shutdown();server.server_close()

class NorthGeometryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'temp');self.data=Path(self.tmp.name)
  self.profile=load_profile(APP,'shmcvc-north')
 def tearDown(self):self.tmp.cleanup()
 def test_gcj_conversion_roundtrip_and_north_up_orientation(self):
  import numpy as np
  from north_survey import gcj_to_wgs,control_matrix,survey_point
  from mumu_bridge import gcj02,distance
  left={'longitude':121.32658012,'latitude':30.72039867};right={'longitude':121.32735705,'latitude':30.72060777}
  a,b=gcj_to_wgs(left),gcj_to_wgs(right)
  for original,converted in ((left,a),(right,b)):
   lon,lat=gcj02(converted['longitude'],converted['latitude']);self.assertAlmostEqual(lon,original['longitude'],places=9);self.assertAlmostEqual(lat,original['latitude'],places=9)
  matrix=control_matrix([300.,1524.],[923.,1327.],a,b)
  self.assertLess(np.linalg.det(matrix),0)
  self.assertLess(distance(survey_point([923,1327],[300,1524],a,matrix),b),.01)
  self.assertGreater(survey_point([300,1424],[300,1524],a,matrix)['latitude'],a['latitude'])
  self.assertLess(abs(np.linalg.norm(matrix[:,0])*416/50-1),.02)
 def test_all_five_have_independent_original_map_proofs(self):
  proofs=json.loads((APP/'assets/campuses/shmcvc-north/evidence/point-proofs.json').read_text(encoding='utf8'))
  self.assertEqual(set(proofs),set(self.profile['checkpoints']))
  for name,proof in proofs.items():
   self.assertEqual(proof['verified_name'],name);self.assertEqual(proof['verified_from'],'original_app_map')
   self.assertLessEqual(proof['spread_m'],3);self.assertLessEqual(proof['independent_error_m'],3)
   self.assertEqual(proof['coordinate'],self.profile['checkpoints'][name])
 def test_graph_routes_all_targets_and_never_adds_field_chords(self):
  from checkpoint_calibration import graph_for
  from mumu_bridge import distance
  road=graph_for(APP,self.data,self.profile)
  self.assertEqual(catalog(APP,self.profile)['field_order'],[])
  self.assertTrue(all(not k.startswith('checkpoint_') for k in road.nodes))
  for start in self.profile['checkpoints'].values():
   for end in self.profile['checkpoints'].values():
    _,stats=road.route(start,end,max_snap=12);self.assertLessEqual(stats['target_road_gap_m'],12)
  loop=self.profile['loop_waypoints'];total=0
  for a,b in zip(self.profile['distance_loop'],self.profile['distance_loop'][1:]+self.profile['distance_loop'][:1]):
   _,stats=road.route(loop[a],loop[b],max_snap=12);total+=stats['distance_m']
  self.assertGreater(total,350);self.assertLess(total,600)
 def test_profile_scoped_names_do_not_confuse_sequence_with_address(self):
  from vision_runner import checkpoint_label
  self.assertEqual(checkpoint_label('下一个点位：3号点 田径场5号点',self.profile),'田径场5号点')
  self.assertIsNone(checkpoint_label('下一个点位：3号点',self.profile))
  self.assertIsNone(checkpoint_label('固定点 操场1',self.profile))
  self.assertIsNone(checkpoint_label('固定点 篮球架 田径场旗杆处',self.profile))
 def test_five_user_frames_read_names_and_distinct_sequence_progress(self):
  from vision_runner import OCR,read_checkpoint
  ocr=OCR(APP/'ocr_worker.ps1')
  try:
   for number,(file,name) in enumerate(zip(('preparation','point2','point3','point4','point5'),('田径场司令台','田径场锤炼意志','田径场5号点','篮球架','田径场旗杆处'))):
    with self.subTest(file=file):
     value=read_checkpoint(Image.open(APP/'testdata/north'/f'{file}.png'),ocr,self.profile,self.data)
     self.assertEqual(value['name'],name);self.assertEqual(value['passed'],number);self.assertFalse(value['all_passed'])
  finally:ocr.close()
 def test_glyph_template_rejects_blank_and_unrelated_popup_labels(self):
  from vision_runner import window_template_name
  original=Image.open(APP/'testdata/north/point4.png').crop((155,550,260,597))
  self.assertEqual(window_template_name(original,self.profile),'篮球架')
  self.assertIsNone(window_template_name(Image.new('RGB',(105,47),'black'),self.profile))
  unrelated=Image.open(APP/'testdata/north/point3.png').crop((252,500,356,548))
  self.assertIsNone(window_template_name(unrelated,self.profile))
 def test_resume_cannot_attach_legacy_record_to_north(self):
  b=Bridge(ROOT,self.data,APP,auth_enforced=False)
  b.update(phase='paused',action='open-app',metrics={'distance_km':.4,'elapsed':'00:02:00'})
  (b.record_data/'active-run.json').write_text(json.dumps({'campus_id':'shgs-jiading','school':'上海工商职业技术学院·嘉定校区'}),encoding='utf8')
  self.assertEqual(b.start(resume=True)['reason'],'record_context_mismatch');self.assertIsNone(b.thread)
 def test_unclear_north_preparation_target_never_presses_start(self):
  import runner_engine
  from runner_engine import HOME,PREP
  r=Runner(APP,self.data,lambda **v:None,threading.Event(),'shmcvc-north')
  class Device:
   stage=HOME
   def activity(self):return self.stage
   def adb(self,*args,**kw):return b'device' if args==('get-state',) else b''
   def read_ui(self,full=False):
    return {'package':'run.xbud.android','nodes':[{'id':'tvDistance','text':'17'},{'text':'学分跑'}]}
   def location(self,p):pass
   def wait_gps(self,p):return p
   def screenshot(self,p):return Image.new('RGB',(900,1600),'white')
  r.m=Device();r.wait=lambda seconds:None;r._tap_home_run_entry=lambda ui:setattr(r.m,'stage',PREP)
  clicks=[]
  def click(ui,key):clicks.append(key);return True
  r.click_id=click
  with patch.object(runner_engine,'OCR',return_value=Mock()),patch.object(runner_engine,'read_checkpoint',return_value={'observed_name':None,'name':None,'all_passed':False,'passed':0}):
   with self.assertRaisesRegex(RuntimeError,'未开始运动'):r.prepare()
  self.assertNotIn('btnStart',clicks);self.assertFalse(r.start_requested);self.assertFalse(r.started)
 def test_current_mumu_activity_output_and_ad_close_are_supported(self):
  from mumu_bridge import MuMu
  m=MuMu()
  with patch.object(m,'adb',return_value=b'  ResumedActivity: ActivityRecord{abc u0 run.xbud.android/.mvp.ui.other.MainActivity t5}'):
   self.assertEqual(m.activity(),'run.xbud.android/.mvp.ui.other.MainActivity')
  r=Runner(APP,self.data,lambda **v:None,threading.Event())
  ui={'package':'run.xbud.android','nodes':[{'id':'beizi_interstitial_ad_close_container_rl','bounds':[10,10,30,30]}]}
  with patch.object(r.m,'read_ui',return_value=ui),patch.object(r,'tap') as tap:
   self.assertTrue(r._dismiss_blocking_ui('run.xbud.android/com.beizi.ad.v2.activity.BeiZiNewInterstitialActivity'))
   tap.assert_called_once_with(20,20)

if __name__=='__main__':unittest.main()
