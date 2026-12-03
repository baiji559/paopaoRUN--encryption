"""Build North assets only after all five independent map proofs are present."""
from pathlib import Path
import json,sys,math
import numpy as np
ROOT=Path(__file__).resolve().parents[2];APP=Path(__file__).parent
sys.path[:0]=[str(APP),str(ROOT/'work/mumu')]
from north_survey import gcj_to_wgs,control_matrix,survey_point
from mumu_bridge import checked_point,distance
from campus_routes import RoadGraph
ASSETS=APP/'assets/campuses/shmcvc-north'
def load(p):return json.loads(p.read_text(encoding='utf8'))
def dump(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def build():
 profile=load(ASSETS/'profile.json');catalog=load(ASSETS/'catalog.json');survey=load(ASSETS/'evidence/survey.json')
 left=gcj_to_wgs({'longitude':121.32658012,'latitude':30.72039867})
 right=gcj_to_wgs({'longitude':121.32735705,'latitude':30.72060777})
 matrix=control_matrix([300.,1524.],[923.,1327.],left,right)
 if abs(np.linalg.norm(matrix[:,0])*416/50-1)>.05:raise RuntimeError('Independent 50m scale check failed')
 proofs=load(ASSETS/'evidence/point-proofs.json')
 for name in catalog['points']:
  proof=proofs[name]
  if proof['verified_name']!=name or not 0<=proof['spread_m']<=3 or not 0<=proof['independent_error_m']<=3:raise RuntimeError('Point proof failed: '+name)
  if proof.get('verified_from')!='original_app_map':raise RuntimeError('Missing original-map evidence')
  point=checked_point(proof['coordinate'])
  if distance(left,point)>350:raise RuntimeError('Checkpoint outside northern campus')
 vertices=[[518,700],[640,705],[745,745],[808,812],[837,902],[856,1038],[880,1195],[908,1370],[935,1550],[959,1730],[961,1855],[924,1945],[855,2020],[760,2070],[650,2082],[537,2057],[437,2010],[365,1925],[326,1808],[299,1630],[273,1450],[245,1270],[216,1105],[210,1000],[230,906],[282,820],[351,760],[435,720]]
 nodes={'track_'+str(i):survey_point(p,[300.,1524.],left,matrix) for i,p in enumerate(vertices)}
 edges=[['track_'+str(i),'track_'+str((i+1)%len(vertices))] for i in range(len(vertices))]
 graph={'campus_id':'shmcvc-north','coordinate_system':'WGS84','nodes':nodes,'edges':edges,'source':'Manual reviewed track perimeter in user satellite image, referenced by two GCJ-02 survey pins and independent 50m scale bar. Target coordinates separately verified in original application.','source_pixel_vertices':vertices,'attribution':'User-supplied satellite image for local route review; no imagery redistributed in runtime.'}
 stage=ROOT/'temp/north-graph-validation.json';dump(stage,graph);road=RoadGraph(stage)
 circumference=sum(distance(nodes[x],nodes[y]) for x,y in edges)
 if not 350<circumference<600:raise RuntimeError('Unexpected track length')
 max_gap=0.
 for name,proof in proofs.items():
  _,stats=road.route(left,proof['coordinate'],max_snap=12);max_gap=max(max_gap,stats['target_road_gap_m'])
 profile.update(seed_wgs84=left,checkpoints={name:proofs[name]['coordinate'] for name in catalog['points']},distance_loop=['loop_north','loop_east','loop_south','loop_west'],loop_waypoints={key:nodes['track_'+str(i)] for key,i in [('loop_north',0),('loop_east',7),('loop_south',13),('loop_west',20)]},max_road_snap_m=12,route_ready=True,setup_message='五个点位已完成坐标复核，路线已配置；实际达标与次数以小步点确认为准。')
 profile['evidence'].update(map='Five original target screenshots plus five preparation-only geometric calibrations; three samples and independent fourth sample per checkpoint.',required_checkpoints='Five distinct names and sequence shown in user screenshots.',coordinates_verified=True,live_run_verified=False,maximum_independent_error_m=max(p['independent_error_m'] for p in proofs.values()),track_perimeter_m=circumference,maximum_target_road_gap_m=max_gap,survey_controls_are_checkpoints=False)
 for item in catalog['points'].values():item['coordinate_status']='original_map_independently_verified'
 dump(ASSETS/'graph.json',graph);dump(ASSETS/'profile.json',profile);dump(ASSETS/'catalog.json',catalog)
 print(json.dumps({'checkpoint_count':len(profile['checkpoints']),'track_perimeter_m':circumference,'maximum_target_road_gap_m':max_gap,'route_ready':True,'live_run_verified':False},ensure_ascii=False))
if __name__=='__main__':build()
