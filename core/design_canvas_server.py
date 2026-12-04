"""Authenticated loopback-only screenshot canvas. No AI/model API caller."""
from pathlib import Path
import argparse,hmac,json,os,secrets,sys,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import design_canvas as canvas

class CanvasServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=False
    def __init__(self,root,session_id,native_factory=None):
        self.root=Path(root).resolve();self.session_id=session_id
        self.secret=canvas.token(self.root,session_id);self.nonce=secrets.token_hex(32)
        self.native_factory=native_factory
        super().__init__(('127.0.0.1',0),Handler)
        self.origin='http://127.0.0.1:'+str(self.server_address[1])
        self.ready={'session_id':session_id,'port':self.server_address[1],'pid':os.getpid(),'instance_nonce':self.nonce,
            'server_source_sha256':canvas.digest(self.root/'core/design_canvas_server.py'),
            'core_source_sha256':canvas.digest(self.root/'core/design_canvas.py'),'started_at':canvas.now()}

class Handler(BaseHTTPRequestHandler):
    server_version='ArchJIA-Canvas/1'
    def log_message(self,*args):pass
    def _send(self,status,value,mime='application/json; charset=utf-8'):
        raw=canvas.encoded(value) if isinstance(value,dict) else value
        self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers();self.wfile.write(raw)
    def _guard(self,auth=True):
        if self.client_address[0]!='127.0.0.1' or self.headers.get('Host')!='127.0.0.1:'+str(self.server.server_address[1]):raise PermissionError('Only this exact local canvas origin is accepted')
        origin=self.headers.get('Origin')
        if origin is not None and origin!=self.server.origin:raise PermissionError('Foreign/null origins are not accepted')
        if self.headers.get('Sec-Fetch-Site')=='cross-site':raise PermissionError('Cross-site canvas requests are rejected')
        if auth:
            value=self.headers.get('Authorization','')
            if not hmac.compare_digest(value,'Bearer '+self.server.secret):raise PermissionError('Canvas authorization is required')
    def _json(self):
        if self.headers.get('Content-Type','').split(';')[0].strip()!='application/json':raise ValueError('Use a JSON request')
        size=self.headers.get('Content-Length','')
        if not size.isdigit() or not 0<int(size)<=canvas.MAX_IMAGE_BYTES*4//3+8192:raise ValueError('Canvas request is empty or too large')
        raw=self.rfile.read(int(size))
        def pairs(items):
            out={}
            for k,v in items:
                if k in out:raise ValueError('Duplicate JSON field')
                out[k]=v
            return out
        def bad(value):raise ValueError('Non-finite JSON number')
        data=json.loads(raw.decode('utf-8'),object_pairs_hook=pairs,parse_constant=bad)
        if not isinstance(data,dict):raise ValueError('Canvas body must be an object')
        return data
    def _error(self,error):
        # Never echo the private URL credential, headers, or exception traceback.
        self._send(403 if isinstance(error,PermissionError) else 400,{'ok':False,'error':str(error).replace(self.server.secret,'[redacted]')[:1200],
            'automatic_replay':False,'native_model_modified':False})
    def do_GET(self):
        try:
            path=urlsplit(self.path)
            if path.query or path.fragment:raise ValueError('Canvas endpoints do not accept query credentials')
            if path.path=='/':
                self._guard(auth=False)
                file=canvas.safe(self.server.root,'assets/design-canvas/index.html')
                return self._send(200,file.read_bytes(),'text/html; charset=utf-8')
            self._guard()
            if path.path=='/api/health':return self._send(200,{'ok':True,'product':'ArchJIA','schema_version':canvas.SCHEMA,**self.server.ready})
            if path.path=='/api/state':return self._send(200,canvas.state(self.server.root,self.server.session_id))
            if path.path.startswith('/api/image/'):
                file,mime=canvas.image_file(self.server.root,self.server.session_id,path.path.removeprefix('/api/image/'))
                return self._send(200,file.read_bytes(),mime)
            self._send(404,{'ok':False,'error':'Canvas endpoint not found'})
        except Exception as error:self._error(error)
    def do_POST(self):
        try:
            self._guard();data=self._json();path=urlsplit(self.path)
            if path.query or path.fragment:raise ValueError('Unexpected endpoint query')
            root,session=self.server.root,self.server.session_id
            def exact(required,optional=()):
                if set(data)-set(required)-set(optional) or set(required)-set(data):raise ValueError('Unexpected canvas parameters')
            if path.path=='/api/capture':
                exact(());result=canvas.capture(root,session,self.server.native_factory)
            elif path.path=='/api/import':
                exact(('data_url',),('label',));result=canvas.import_data(root,session,data['data_url'],data.get('label','Imported image'))
            elif path.path=='/api/request':
                exact(('image_id','prompt'),('region',));result=canvas.request_edit(root,session,data['image_id'],data['prompt'],data.get('region'))
            elif path.path=='/api/layout':
                exact(('image_id','x','y'));result=canvas.move(root,session,data['image_id'],data['x'],data['y'])
            elif path.path=='/api/close':
                exact(());result=canvas.mark_closed(root,session)
                threading.Thread(target=self.server.shutdown,daemon=True).start()
            else:return self._send(404,{'ok':False,'error':'Canvas endpoint not found'})
            self._send(200,result)
        except Exception as error:self._error(error)
    def do_OPTIONS(self):
        self._send(403,{'ok':False,'error':'Cross-origin access is not supported'})

def serve(root,session_id):
    root=Path(root).resolve();location,data=canvas.load(root,session_id)
    if data['closed']:raise ValueError('Closed canvas sessions are not silently reopened')
    server=CanvasServer(root,session_id)
    ready=canvas.safe(location,'ready.json')
    if ready.exists():raise ValueError('Canvas readiness record already exists; inspect the original listener')
    with ready.open('xb') as stream:stream.write(canvas.encoded(server.ready))
    try:server.serve_forever(poll_interval=.2)
    finally:server.server_close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True);parser.add_argument('--session-id',required=True)
    args=parser.parse_args();serve(args.root,args.session_id)
