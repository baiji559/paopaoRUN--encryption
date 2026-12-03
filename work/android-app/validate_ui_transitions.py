"""Fake loopback state server; never calls ADB/MuMu or the original app."""
import json,threading,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[2];DATA=ROOT/'Runner/data';OUT=Path(__file__).parent/'.impeccable/review';OUT.mkdir(parents=True,exist_ok=True)
token=json.loads((DATA/'connection.json').read_text())['token'];control=OUT/'ui-test-control.json';log=OUT/'ui-test-posts.jsonl'
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  state=json.loads(control.read_text(encoding='utf8'));state.update(simulation=True,environment={'mumu':True},metrics={'distance_km':.4,'pace':"5'30\"",'cadence':80},logs=['仅验证界面状态；未连接运动账号。'])
  raw=json.dumps(state,ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
 def do_POST(self):
  self.rfile.read(int(self.headers.get('Content-Length','0')))
  with log.open('a',encoding='utf8') as f:f.write(json.dumps({'path':self.path,'simulation':True})+'\n')
  raw=b'{"simulation":true,"started":false}';self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
control.write_text(json.dumps({'phase':'running','title':'界面验证：运行中','detail':'模拟状态，不会运行或提交运动。','progress':45},ensure_ascii=False),encoding='utf8')
server=ThreadingHTTPServer(('127.0.0.1',38261),Handler);server.serve_forever()
