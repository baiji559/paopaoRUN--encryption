"""Trace the visible map's white walking roads into a local WGS84 graph.

These are approximate map traces, not a surveyed campus route. The source frame
and pixel vertices are retained so each segment can be inspected.
"""
from pathlib import Path
import json
import numpy as np
from campus_vision import offset_point
from mumu_bridge import LAB, save_json

frozen=LAB/'validation/visible-road-source-camera.json'
if not frozen.exists():
    frozen.write_bytes((LAB/'validation/campus-camera.json').read_bytes())
camera=json.loads(frozen.read_text(encoding='utf8'))
source=LAB/'validation/calibration-20261129-201756/base.png'
# Pixel coordinates refer only to the inspected source frame above.
pixels={
 'center':(450,853),'main':(495,830),'bend':(565,905),
 'se1':(619,985),'se2':(650,1030),'south':(633,1121),
 'southwest':(443,1124),'swbend':(446,1020),'swbend2':(465,957),'swbend3':(468,916),
 'n1':(396,684),'n2':(353,613),'n3':(307,646),'n4':(301,660),'n5':(313,688),
 'w1':(234,793),'w2':(217,763),'w3':(315,689),
 'w4':(132,910),'w5':(161,949),'w6':(275,872),'w7':(332,951),
 'w8':(231,1017),'w9':(206,977),'w10':(132,1101),'w11':(128,1121),'w12':(146,1145),
 'cross_e':(690,785),'east1':(813,703),'east2':(900,651),
 'e_branch':(771,626),'e_lane':(804,598),'target_lane':(856,562),
 'inner_e':(600,650),'inner_e2':(656,624),'inner_e3':(664,633),
 'n_e':(508,495),'n_e2':(566,465),'n_e3':(592,498),'n_e4':(646,483),
 'e_bend':(710,592),'e_cross':(756,607),'north':(683,390),
}
chains=[
 ['n2','n1','main','bend','se1','se2','south','southwest','swbend','swbend2','swbend3','center','main'],
 ['main','cross_e','east1','east2'],['east1','e_branch','e_lane','target_lane'],
 ['n2','n_e','n_e2','north'],['n_e2','n_e3','n_e4','e_bend','e_cross','e_branch'],
 ['cross_e','inner_e','inner_e2','e_bend'],['inner_e2','inner_e3'],
 ['n2','n3','n4','n5','w3','w2','w1','w6','w7','w8','w9','w5','w4','w1'],
 ['w5','w6'],['w7','center'],['w8','w10','w11','w12','southwest'],
]
matrix=np.asarray(camera['pixels_per_meter_matrix']);own=np.array([camera['target']['markers']['current']['x'],camera['target']['markers']['current']['y']])
origin=camera['sample_gps'][0]
nodes={key:offset_point(origin,*np.linalg.solve(matrix,np.asarray(pixel)-own)) for key,pixel in pixels.items()}
data={'coordinate_system':'WGS84','source':'Manual trace of white road centrelines in the locally inspected preparation map',
      'source_frame':str(source),'source_pixel_vertices':pixels,
      'attribution':'道路依据本机小步点中的高德地图画面手工描绘；近似路线，未经实地核对。',
      'coverage':'Only visible campus roads and the currently visible checkpoint approach; stop for points outside this graph.',
      'nodes':nodes,'edges':[list(edge) for chain in chains for edge in zip(chain,chain[1:])]}
out=LAB/'validation/campus-visible-roads.json';save_json(out,data);print(out)
