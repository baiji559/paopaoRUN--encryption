"""Calibrate an already-paused advanced run map; restore GPS in finally."""
import json,time
from mumu_bridge import MuMu,LAB,save_json
from campus_vision import camera_from_samples,offset_point,target_position
from mumu_bridge import distance
m=MuMu();expected='run.xbud.android/.mvp.ui.sport.run.RunAdvancedActivity'
if m.activity()!=expected:raise RuntimeError('Expected existing paused advanced run map.')
origin=m.gps();folder=LAB/'validation'/time.strftime('paused-calibration-%Y%m%d-%H%M%S');folder.mkdir()
samples=[]
try:
 for name,p in [('base',origin),('east',offset_point(origin,24,0)),('north',offset_point(origin,0,24))]:
  if m.activity()!=expected:raise RuntimeError('Run page changed during calibration.')
  m.location(p);gps=m.wait_gps(p);frame=m.capture_settled(folder/(name+'.png'),delay=4)
  samples.append((frame,gps));print(name,'captured',flush=True)
 camera=camera_from_samples(*(s[0] for s in samples),*(s[1] for s in samples))
 targets=[target_position(f,g,camera) for f,g in samples]
 spread=max(distance(targets[0],t) for t in targets[1:])
 if spread>8:raise RuntimeError(f'Unstable target calibration ({spread:.1f} m).')
 camera.update({'gps_origin':origin,'target':targets[0],'sample_gps':[s[1] for s in samples],'validation_target_spread_m':spread,'source_frames':str(folder)})
 save_json(LAB/'validation/active-campus-camera.json',camera)
 print(json.dumps(camera,ensure_ascii=False,indent=2),flush=True)
finally:
 if m.activity()==expected:
  m.location(origin);m.wait_gps(origin);m.capture_settled(folder/'restored.png',delay=3)
