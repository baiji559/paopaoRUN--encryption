from pathlib import Path
import hashlib
import json
import zipfile
import sys
from PIL import Image,ImageDraw,ImageFont
from campus_routes import RoadGraph
from campus_vision import east_north
from mumu_bridge import LAB,ROOT,save_json
import numpy as np

report={
 'version':'0.3','verified_on':'2026-11-29','mode':'free local MuMu controller',
 'needs_membership':False,'needs_root':False,'needs_phone_connection':False,
 'independent_camera_validation_error_m':.47649254033648203,
 'offline_checks_passed':7,
 'preparation_test':{'session':'controller-20261129-202712','maximum_seconds':12,'commanded_meters':20,'shake_commands':0,'restored_origin':True,'run_started':False},
 'advanced_run_controller_tested':False,'checkpoint_switch_tested':False,
 'academic_result_submission_tested':False,'academic_credit_achieved':False,
 'route_data':'Approximate manual trace of roads visible in local AMap preparation screen; no field verification',
 'road_coverage_complete':False,
}
save_json(LAB/'validation/controller-status-v0.3.json',report)

# Render the route geometry as a fresh diagnostic image (no account screenshots).
plan=json.loads((LAB/'validation/latest-plan.json').read_text(encoding='utf8'))
graph=RoadGraph(LAB/'validation/campus-visible-roads.json');route=plan['route'];origin=route[0]
xy=np.array([east_north(origin,p) for p in list(graph.nodes.values())+route]);low=xy.min(axis=0);high=xy.max(axis=0)
scale=min(880/max(high[0]-low[0],1),620/max(high[1]-low[1],1))
def pixel(p):
 x,y=east_north(origin,p);return round(40+(x-low[0])*scale),round(100+(high[1]-y)*scale)
img=Image.new('RGB',(960,820),'#f7faf9');draw=ImageDraw.Draw(img)
font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',22);small=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',17)
draw.text((30,20),f"当前点位路线约 {plan['stats']['distance_m']:.0f} 米",font=font,fill='#17252b')
draw.text((30,54),'灰色：近似道路　蓝色：规划路线　绿色：起点　橙色：当前点位',font=small,fill='#52645e')
for a,b in graph.edges:draw.line([pixel(graph.nodes[a]),pixel(graph.nodes[b])],fill='#cad8d1',width=5)
draw.line([pixel(p) for p in route],fill='#1469ad',width=6)
for p,color in [(route[0],'#087f5b'),(route[-1],'#e67700')]:
 x,y=pixel(p);draw.ellipse((x-9,y-9,x+9,y+9),fill=color)
draw.text((30,760),'仅为当前点位预览；道路未经实地核对，学分跑及成绩认可未验证。',font=small,fill='#52645e')
img.save(LAB/'validation/路线预览.png')

# PowerShell 5.1 requires BOM for source files containing Chinese literals.
ps=LAB/'run-controller.ps1';ps.write_text(ps.read_text(encoding='utf-8-sig'),encoding='utf-8-sig')
names=['campus_controller.py','campus_vision.py','campus_routes.py','mumu_bridge.py','validate_controller.py',
       'build_ui_reader.py','build_visible_roads.py','package_controller.py','run-controller.ps1',
       '预览路线.cmd','开始点位控制.cmd','免费控制器说明.txt','MuMu定位测试.ps1','MuMu坐标转换.ps1','casual-test-route.csv',
       'validation/campus-camera.json','validation/visible-road-source-camera.json','validation/campus-visible-roads.json',
       'validation/路线预览.html','validation/路线预览.png','validation/latest-plan.json','validation/current-checkpoint-route.csv',
       'validation/controller-status-v0.3.json','validation/controller-20261129-202712/events.jsonl',
       'validation/calibration-20261129-201756/base.png','validation/calibration-20261129-201756/east.png',
       'validation/calibration-20261129-201756/north.png','validation/calibration-20261129-201756/check.png']
dest=ROOT/'outputs/MuMu-免费本地点位控制器-v0.3.zip'
with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
 for name in names:
  file=LAB/name;z.write(file,file.relative_to(ROOT).as_posix())
 apk=ROOT/'outputs/MuMu-本地运动读数-v1.0.apk';z.write(apk,apk.relative_to(ROOT).as_posix())
 z.writestr('使用入口.txt','本机已有工作目录：E:\\AndroidLab\\Xiaobudian\\work\\mumu\n先阅读 免费控制器说明.txt，双击 预览路线.cmd。\n脚本会调用 E 盘 MuMu 与本机已有 Python；不是独立运行的 EXE。\n如需还原压缩包，按相同结构解压至 E:\\AndroidLab\\Xiaobudian。\n')
with zipfile.ZipFile(dest) as z:
 assert z.testzip() is None
 assert not any(n.endswith(('.pk8','.der','.db')) for n in z.namelist())
print(dest);print('bytes',dest.stat().st_size,'sha256',hashlib.sha256(dest.read_bytes()).hexdigest())
