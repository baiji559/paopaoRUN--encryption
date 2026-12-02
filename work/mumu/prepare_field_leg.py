"""Add the inspected, unobstructed sports-field approach to point 5."""
import json
from mumu_bridge import MuMu,LAB,save_json
from campus_vision import target_position
from campus_routes import RoadGraph
m=MuMu();camera=json.loads((LAB/'validation/active-campus-camera.json').read_text(encoding='utf8'))
gps=m.gps();frame=m.screenshot(LAB/'validation/field-leg-source.png');target=target_position(frame,gps,camera)
graphpath=LAB/'validation/campus-visible-roads.json';data=json.loads(graphpath.read_text(encoding='utf8'));graph=RoadGraph(graphpath)
gap,a,b,f,xy=graph.project(gps)
if gap>20:raise RuntimeError('Current point is not close enough to the reviewed road graph.')
data['nodes'].update({'field_entry':gps,'field_checkpoint5':{'longitude':target['longitude'],'latitude':target['latitude']}})
data['edges'].extend([['field_entry',a],['field_entry',b],['field_entry','field_checkpoint5']])
data['field_leg_note']='Direct segment inspected in field-leg-source.png: from current position across unobstructed sports field to 操场4 (point 5).'
out=LAB/'validation/campus-field-leg.json';save_json(out,data)
print(json.dumps({'graph':str(out),'target':target,'entry_road_gap_m':gap},ensure_ascii=False,indent=2))
