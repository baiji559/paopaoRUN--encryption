"""Prepare the bounded campus profile from the five verified on-screen pins."""
import json,sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2];LAB=ROOT/'work/mumu'
sys.path.insert(0,str(LAB))
from campus_vision import passed_markers,offset_point
from mumu_bridge import MuMu,save_json
from campus_routes import RoadGraph
out=Path(__file__).parent/'assets';out.mkdir(exist_ok=True)
image=LAB/'validation/qualified-five-checkpoints-screen.png'
pins=passed_markers(image)
if len(pins)!=5:raise RuntimeError(f'Expected five verified passed pins, got {len(pins)}')
pins.sort(key=lambda p:p['x']);left=sorted(pins[:2],key=lambda p:p['y'])
ordered={'操场1':left[0],'操场5':left[1],'操场4':pins[2],'西5号点':pins[3],'西3号点':pins[4]}
gps=MuMu().gps();matrix=np.array([[1.69,0],[0,-1.69]])
points={name:offset_point(gps,*np.linalg.solve(matrix,np.array([p['x']-449.5,p['y']-799.5]))) for name,p in ordered.items()}
profile={'school':'上海工商职业技术学院·嘉定校区','package':'run.xbud.android','version':'2.6.8','min_km':1.0,'finish_km':1.12,'pace_min':3.0,'pace_max':10.0,'cadence_min':40,'cadence_max':300,'open_hour':6,'close_hour':22,'speed_mps':3.4,'shake_commands_per_minute':120,'seed_wgs84':{'longitude':121.17493234006596,'latitude':31.358094474389986},'checkpoints':points,'evidence':'Five passed markers in qualified-five-checkpoints-screen.png, same map scale and final GPS fix; approximate coordinates checked against earlier independent calibrations.'}
save_json(out/'school-profile.json',profile)
data=json.loads((LAB/'validation/campus-visible-roads.json').read_text(encoding='utf8'));graph=RoadGraph(LAB/'validation/campus-visible-roads.json')
for name,p in points.items():
 gap,a,b,f,xy=graph.project(p)
 if gap>60:raise RuntimeError('Checkpoint outside reviewed campus: '+name)
 key='checkpoint_'+name;data['nodes'][key]=p;data['edges'].extend([[key,a],[key,b]])
# These two field approaches are visible and were traversed in the completed run.
data['edges'].extend([['checkpoint_操场1','checkpoint_操场5'],['checkpoint_操场5','checkpoint_操场4']])
data['attribution']='本机已核验校区道路和操场点位；仅适用于本校嘉定校区。'
save_json(out/'campus-graph.json',data)
print(json.dumps({'profile':str(out/'school-profile.json'),'checkpoints':points},ensure_ascii=False,indent=2))
