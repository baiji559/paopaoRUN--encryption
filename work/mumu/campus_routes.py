"""Walking-graph routing and an offline SVG preview, using WGS84 coordinates."""
import csv
import heapq
import html
import json
import math
from pathlib import Path
import numpy as np
from campus_vision import east_north, offset_point
from mumu_bridge import checked_point, distance

class RoadGraph:
    def __init__(self,path):
        data=json.loads(Path(path).read_text(encoding='utf8'))
        self.nodes={};self.edges=[];self.adj={}
        self.attribution=data.get('attribution','Manually reviewed local walking graph')
        if 'elements' in data:
            nodes={str(e['id']):{'longitude':e['lon'],'latitude':e['lat']} for e in data['elements'] if e['type']=='node'}
            for way in data['elements']:
                if way['type']!='way':continue
                tags=way.get('tags',{})
                if tags.get('foot') in ('no','use_sidepath') or tags.get('highway') in ('motorway','motorway_link','trunk','trunk_link','construction','proposed'):continue
                ids=list(map(str,way.get('nodes',[])))
                for a,b in zip(ids,ids[1:]):
                    if a in nodes and b in nodes:self.nodes[a]=nodes[a];self.nodes[b]=nodes[b];self.edges.append((a,b))
        else:
            self.nodes={str(k):checked_point(v) for k,v in data['nodes'].items()}
            self.edges=[tuple(map(str,e)) for e in data['edges']]
        if not self.edges:raise ValueError('No walking graph edges.')
        self.origin=next(iter(self.nodes.values()))
        self.xy={k:east_north(self.origin,p) for k,p in self.nodes.items()}
        for a,b in self.edges:
            d=distance(self.nodes[a],self.nodes[b])
            self.adj.setdefault(a,[]).append((b,d));self.adj.setdefault(b,[]).append((a,d))

    def project(self,point):
        xy=east_north(self.origin,point);best=None
        for a,b in self.edges:
            av,bv=self.xy[a],self.xy[b];dv=bv-av
            f=float(np.clip(np.dot(xy-av,dv)/max(1e-10,np.dot(dv,dv)),0,1))
            snap=av+dv*f;gap=float(np.linalg.norm(xy-snap))
            if best is None or gap<best[0]:best=(gap,a,b,f,snap)
        return best

    def route(self,start,end,max_snap=35):
        s=self.project(start);t=self.project(end)
        if max(s[0],t[0])>max_snap:
            raise ValueError(f'Point too far from mapped walking roads (start {s[0]:.1f} m, target {t[0]:.1f} m). Review/add roads first.')
        # Attach temporary nodes to both ends of their nearest road segments.
        adj={k:list(v) for k,v in self.adj.items()}
        for key,pr in [('@start',s),('@end',t)]:
            _,a,b,f,xy=pr
            adj[key]=[]
            for k in (a,b):
                d=float(np.linalg.norm(xy-self.xy[k]));adj[key].append((k,d));adj.setdefault(k,[]).append((key,d))
        if set(s[1:3])==set(t[1:3]):
            d=float(np.linalg.norm(s[4]-t[4]));adj['@start'].append(('@end',d));adj['@end'].append(('@start',d))
        best={'@start':0.};parents={};queue=[(0.,'@start')]
        while queue:
            cost,key=heapq.heappop(queue)
            if cost>best[key]+1e-9:continue
            if key=='@end':break
            for nxt,extra in adj.get(key,[]):
                candidate=cost+extra
                if candidate<best.get(nxt,math.inf):best[nxt]=candidate;parents[nxt]=key;heapq.heappush(queue,(candidate,nxt))
        if '@end' not in best:raise ValueError('Start and target are in disconnected walking-road components.')
        keys=['@end']
        while keys[-1]!='@start':keys.append(parents[keys[-1]])
        keys.reverse();snaps={'@start':offset_point(self.origin,*s[4]),'@end':offset_point(self.origin,*t[4])}
        points=[start]+[(snaps[k] if k in snaps else self.nodes[k]) for k in keys]+[end]
        compact=[checked_point(points[0])]
        for p in points[1:]:
            if distance(compact[-1],p)>.05:compact.append(checked_point(p))
        return compact,{'start_road_gap_m':s[0],'target_road_gap_m':t[0],
                        'distance_m':sum(distance(a,b) for a,b in zip(compact,compact[1:]))}

def write_csv(path,points):
    with Path(path).open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['longitude','latitude']);w.writeheader();w.writerows(points)

def preview(path,graph,route,stats,speed):
    origin=route[0];allpoints=list(graph.nodes.values())+route
    xy=np.array([east_north(origin,p) for p in allpoints]);low=xy.min(axis=0);high=xy.max(axis=0)
    scale=min(880/max(high[0]-low[0],1),620/max(high[1]-low[1],1))
    def point(p):
        x,y=east_north(origin,p);return 40+(x-low[0])*scale,40+(high[1]-y)*scale
    def pair(p):return ','.join(f'{v:.1f}' for v in point(p))
    roads=''.join(f'<line x1="{point(graph.nodes[a])[0]:.1f}" y1="{point(graph.nodes[a])[1]:.1f}" x2="{point(graph.nodes[b])[0]:.1f}" y2="{point(graph.nodes[b])[1]:.1f}"/>' for a,b in graph.edges)
    markers=''.join(f'<circle cx="{point(p)[0]:.1f}" cy="{point(p)[1]:.1f}" r="8" fill="{color}"/><text x="{point(p)[0]+12:.1f}" y="{point(p)[1]-12:.1f}">{label}</text>' for p,color,label in [(route[0],'#087f5b','起点'),(route[-1],'#e67700','当前点位')])
    text=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>MuMu 本地路线预览</title>
<style>body{{font-family:system-ui,"Microsoft YaHei",sans-serif;max-width:980px;margin:32px auto;padding:0 16px;color:#17252b;background:#f7faf9}}h1{{font-size:24px}}svg{{width:100%;border:1px solid #d7e2df;background:white;border-radius:12px}}p{{line-height:1.7}}text{{font-size:16px;paint-order:stroke;stroke:white;stroke-width:4px}}small{{color:#52645e}}</style>
<h1>当前点位路线预览</h1><p>沿图中道路约 <b>{stats['distance_m']:.0f} 米</b> · 设置速度 {speed:.1f} 米/秒 · 预计 {stats['distance_m']/speed:.0f} 秒。<br>起点距道路 {stats['start_road_gap_m']:.1f} 米，点位距道路 {stats['target_road_gap_m']:.1f} 米；端点短连线仍需人工核对。</p>
<svg viewBox="0 0 960 700" role="img" aria-label="灰色为道路，蓝色为规划路线，绿色为起点，橙色为当前点位"><g stroke="#cedbd6" stroke-width="4" stroke-linecap="round">{roads}</g><polyline points="{' '.join(pair(p) for p in route)}" fill="none" stroke="#1469ad" stroke-width="5" stroke-linejoin="round"/>{markers}</svg>
<p>这里只预览当前点位。点位切换后需要重新规划；距离、步频和学校最终认定尚不能由预览证明。</p><small>{html.escape(graph.attribution)}</small></html>'''
    Path(path).write_text(text,encoding='utf8')
