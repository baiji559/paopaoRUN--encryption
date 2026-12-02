"""Register the first active-map target against its verified preparation fix."""
import json
import numpy as np
from mumu_bridge import MuMu,LAB,save_json
from campus_vision import detect_markers,east_north
m=MuMu()
if m.activity()!='run.xbud.android/.mvp.ui.sport.run.RunAdvancedActivity':raise RuntimeError('No advanced run active.')
old=json.loads((LAB/'validation/visible-road-source-camera.json').read_text(encoding='utf8'))
frame=m.screenshot(LAB/'validation/qualified-active-camera.png');gps=m.gps();marks=detect_markers(frame)
dx,dy=east_north(gps,old['target']);vx=marks['target']['x']-marks['current']['x'];vy=marks['target']['y']-marks['current']['y']
a=(vx*dx-vy*dy)/(dx*dx+dy*dy);b=(vx*dy+vy*dx)/(dx*dx+dy*dy)
if not .2<a<30 or abs(b)>a*.08:raise RuntimeError('Map registration incompatible with north-up map.')
camera={'pixels_per_meter_matrix':[[a,b],[b,-a]],'frame_width':marks['width'],'frame_height':marks['height'],
        'registered_known_target':old['target'],'bootstrap_gps':gps,'note':'Registered against same named first checkpoint; verify geometry during actual movement.'}
save_json(LAB/'validation/active-campus-camera.json',camera)
print(json.dumps(camera,ensure_ascii=False,indent=2))
