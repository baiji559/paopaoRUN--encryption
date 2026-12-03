"""Download only public OSM walking ways near the campus (WGS84)."""
from pathlib import Path
import json
import urllib.request
import urllib.parse

dest=Path(__file__).resolve().parent/'validation/public-campus-roads.json'
query='[out:json][timeout:25];way[highway][highway!~"^(motorway|trunk|construction|proposed)$"](31.353,121.169,31.363,121.183);(._;>;);out body;'
errors=[]
for endpoint in ['https://overpass.private.coffee/api/interpreter']:
    try:
        req=urllib.request.Request(endpoint+'?'+urllib.parse.urlencode({'data':query}),headers={'User-Agent':'LocalMuMuRoutePreview/0.3'})
        with urllib.request.urlopen(req,timeout=35) as response:data=json.load(response)
        if data.get('remark'):raise RuntimeError(data['remark'])
        ways=[e for e in data['elements'] if e['type']=='way']
        if not ways:raise RuntimeError('No mapped roads available.')
        data['source']=endpoint
        data['attribution']='© OpenStreetMap contributors; https://www.openstreetmap.org/copyright; ODbL'
        dest.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
        print(json.dumps({'path':str(dest),'ways':len(ways),'nodes':sum(e['type']=='node' for e in data['elements'])},ensure_ascii=False))
        break
    except Exception as e:errors.append(str(e))
else:raise RuntimeError('; '.join(errors))
