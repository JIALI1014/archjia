"""Real isolated raster operations and authenticated loopback canvas requests."""
import base64,copy,hashlib,json,os,shutil,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
from unittest import mock
from urllib import request as urlrequest
from urllib.error import HTTPError,URLError
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core import design_canvas as c
from core.design_canvas_server import CanvasServer
from extensions import design_canvas as extension
from core.schema import validate_arguments
REAL_WORKER=c.worker

def image_file(path,size=(12,10),color=(30,50,70,255)):
    code="import sys;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/'runtime/interop-site'));from PIL import Image;Image.new('RGBA',tuple(__import__('json').loads(sys.argv[3])),tuple(__import__('json').loads(sys.argv[4]))).save(sys.argv[2])"
    subprocess.run([str(ROOT/'runtime/python/python.exe'),'-X','utf8','-B','-c',code,str(ROOT),str(path),json.dumps(size),json.dumps(color)],check=True,capture_output=True)
    return path
def pixels(path):
    code="import sys,hashlib,json;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/'runtime/interop-site'));from PIL import Image;im=Image.open(sys.argv[2]).convert('RGBA');print(json.dumps({'size':im.size,'pixels':list(im.getdata())}))"
    result=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-X','utf8','-B','-c',code,str(ROOT),str(path)],capture_output=True,text=True,check=True)
    return json.loads(result.stdout)

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-canvas-');self.root=Path(self.temp.name)
        self.patch=mock.patch.object(c,'worker',side_effect=lambda root,params:REAL_WORKER(ROOT,params));self.patch.start()
        self.sid=c.create(self.root,'sketchup');self.location,_=c.load(self.root,self.sid)
        self.png=image_file(self.root/'source.png');self.raw=self.png.read_bytes()
        self.imported=c.import_data(self.root,self.sid,'data:image/png;base64,'+base64.b64encode(self.raw).decode(),'Original')
        self.image_id=self.imported['image_id']
    def tearDown(self):self.patch.stop();self.temp.cleanup()
    def request(self,region=None):
        row=c.request_edit(self.root,self.sid,self.image_id,'Change only the selected part',region)['request']
        claim=c.claim(self.root,self.sid,row['id'],row['request_sha256'])['request'];return row,claim
    def finish(self,row,claim,path,**kwargs):
        return c.complete(self.root,self.sid,row['id'],row['request_sha256'],claim['claim_id'],str(path),c.digest(path),**kwargs)
    def test_import_keeps_original_bytes_and_public_state_has_no_local_paths(self):
        state=c.state(self.root,self.sid)
        self.assertEqual(c.image_file(self.root,self.sid,self.image_id)[0].read_bytes(),self.raw)
        self.assertNotIn(str(self.root),json.dumps(state));self.assertNotIn('token',json.dumps(state))
        self.assertFalse(state['host']['connected']);self.assertFalse(state['native_model_modified'])
        self.assertEqual(c.state(self.root,self.sid,private=True)['images'][0]['image_path'],str(c.image_file(self.root,self.sid,self.image_id)[0]))
    def test_only_actual_png_jpeg_and_bounded_regions_are_accepted(self):
        for url in ['data:image/svg+xml;base64,PHN2Zz4=','data:image/png;base64,'+base64.b64encode(b'fake PNG').decode(),
                    'data:image/jpeg;base64,'+base64.b64encode(self.raw).decode()]:
            with self.subTest(url=url[:30]),self.assertRaises(ValueError):c.import_data(self.root,self.sid,url)
        for region in [{'x':-1,'y':0,'width':2,'height':2},{'x':0,'y':0,'width':13,'height':1},
                       {'x':True,'y':0,'width':1,'height':1},{'x':0,'y':0,'width':1,'height':1,'script':'bad'}]:
            with self.subTest(region=region),self.assertRaises(ValueError):c.request_edit(self.root,self.sid,self.image_id,'test',region)
        self.assertEqual(c.state(self.root,self.sid)['requests'],[])
    def test_exif_rotated_raster_is_rejected_before_region_coordinates_can_drift(self):
        jpeg=self.root/'rotated.jpg'
        code="import sys;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/'runtime/interop-site'));from PIL import Image;im=Image.new('RGB',(12,10));exif=Image.Exif();exif[274]=6;im.save(sys.argv[2],exif=exif)"
        subprocess.run([str(ROOT/'runtime/python/python.exe'),'-X','utf8','-B','-c',code,str(ROOT),str(jpeg)],check=True,capture_output=True)
        with self.assertRaisesRegex(ValueError,'EXIF rotation'):
            c.import_data(self.root,self.sid,'data:image/jpeg;base64,'+base64.b64encode(jpeg.read_bytes()).decode())
    def test_oversized_result_is_rejected_before_file_hash_or_pixel_worker(self):
        row,claim=self.request();huge=self.root/'huge.bin'
        with huge.open('wb') as stream:stream.truncate(c.MAX_IMAGE_BYTES+1)
        with mock.patch.object(c,'digest') as hashed,mock.patch.object(c,'worker') as prepared:
            with self.assertRaisesRegex(ValueError,'16 MiB'):
                c.complete(self.root,self.sid,row['id'],row['request_sha256'],claim['claim_id'],str(huge),'a'*64)
            hashed.assert_not_called();prepared.assert_not_called()
    def test_region_crop_is_real_and_composite_preserves_every_outside_pixel(self):
        region={'x':3,'y':2,'width':4,'height':5};row,claim=self.request(region)
        self.assertEqual(pixels(Path(claim['input_image_path']))['size'],[4,5])
        result=image_file(self.root/'generated.png',(4,5),(210,180,110,255))
        done=self.finish(row,claim,result);evidence=done['completion']['deterministic_composition']
        self.assertTrue(evidence['outside_pixels_unchanged']);self.assertFalse(evidence['result_resized_to_region'])
        output=c.image_file(self.root,self.sid,done['result_image_id'])[0];after=pixels(output);before=pixels(self.png)
        for y in range(10):
            for x in range(12):
                expected=[210,180,110,255] if 3<=x<7 and 2<=y<7 else before['pixels'][y*12+x]
                self.assertEqual(after['pixels'][y*12+x],expected)
        self.assertEqual(c.image_file(self.root,self.sid,self.image_id)[0].read_bytes(),self.raw)
        self.assertEqual(c.state(self.root,self.sid)['images'][1]['parent_id'],self.image_id)
        with self.assertRaisesRegex(ValueError,'cannot replay|claimed'):self.finish(row,claim,result)
    def test_resize_is_an_explicit_regional_choice_and_records_real_dimensions(self):
        row,claim=self.request({'x':0,'y':0,'width':4,'height':3});result=image_file(self.root/'large.png',(8,6))
        with self.assertRaisesRegex(ValueError,'dimensions'):self.finish(row,claim,result)
        self.assertFalse((self.location/'requests'/row['id']/'generated-result.png').exists())
        done=self.finish(row,claim,result,fit_to_region=True)
        evidence=done['completion']['deterministic_composition']
        self.assertTrue(evidence['result_resized_to_region']);self.assertEqual(evidence['generated_dimensions'],[8,6]);self.assertEqual(evidence['resize_method'],'LANCZOS')
        self.assertTrue(evidence['outside_pixels_unchanged'])
    def test_whole_image_result_can_use_real_generated_resolution_as_new_card(self):
        row,claim=self.request()
        result=image_file(self.root/'whole.png',(16,9),(220,180,100,255));done=self.finish(row,claim,result)
        self.assertEqual(c.image_file(self.root,self.sid,done['result_image_id'])[0].read_bytes(),result.read_bytes())
        self.assertFalse(done['native_model_modified']);self.assertEqual(len(c.state(self.root,self.sid)['images']),2)
        self.assertEqual(done['completion']['deterministic_composition']['input_dimensions'],[12,10])
        self.assertEqual(done['completion']['deterministic_composition']['result_dimensions'],[16,9])
        self.assertTrue(done['completion']['deterministic_composition']['aspect_changed'])
    def test_tampered_sources_request_hash_and_duplicate_claim_are_refused(self):
        row,claim=self.request()
        with self.assertRaisesRegex(ValueError,'already claimed'):c.claim(self.root,self.sid,row['id'],row['request_sha256'])
        with self.assertRaisesRegex(ValueError,'changed'):c.claim(self.root,self.sid,row['id'],'0'*64)
        path=self.location/'requests'/row['id']/'request.json';original=path.read_bytes();path.write_bytes(original+b' ')
        with self.assertRaisesRegex(ValueError,'changed'):c.state(self.root,self.sid,private=True)
        path.write_bytes(original)
        c.image_file(self.root,self.sid,self.image_id)[0].write_bytes(self.raw+b'x')
        with self.assertRaisesRegex(ValueError,'changed'):c.claim(self.root,self.sid,row['id'],row['request_sha256'])
    def test_capture_uses_fresh_document_binding_and_keeps_cards_on_failure(self):
        calls=[]
        class Native:
            def __init__(self,root,app):pass
            def call(native,method,args):
                calls.append((method,args))
                if method=='get_document_info':return {'ok':True,'result':{'process_id':123,'document_key':'a'*64,'title':'Test native'}}
                Path(args['output_path']).write_bytes(self.raw);return {'ok':True,'result':{'output_path':args['output_path']}}
        done=c.capture(self.root,self.sid,Native)
        self.assertEqual([x[0] for x in calls],['get_document_info','capture_view','get_document_info'])
        self.assertEqual(calls[1][1]['expected_process_id'],123);self.assertEqual(calls[1][1]['expected_document_key'],'a'*64)
        self.assertTrue(done['state']['host']['observed_at']);self.assertIn('not a continuous',done['state']['host']['connection_scope'])
        class Failure(Native):
            def call(native,*args):raise RuntimeError('host not available')
        with self.assertRaises(RuntimeError):c.capture(self.root,self.sid,Failure)
        state=c.state(self.root,self.sid);self.assertEqual(len(state['images']),2);self.assertFalse(state['host']['connected'])
    def test_changed_document_during_capture_is_not_registered(self):
        count=[0]
        class Native:
            def __init__(self,*args):pass
            def call(native,method,args):
                if method=='get_document_info':
                    count[0]+=1;return {'ok':True,'result':{'process_id':count[0],'document_key':'a'*64}}
                Path(args['output_path']).write_bytes(self.raw);return {'ok':True,'result':{}}
        with self.assertRaisesRegex(ValueError,'changed during'):c.capture(self.root,self.sid,Native)
        self.assertEqual(len(c.state(self.root,self.sid)['images']),1)
    def test_move_close_and_exact_owned_ids(self):
        c.move(self.root,self.sid,self.image_id,-120,333)
        self.assertEqual(c.state(self.root,self.sid)['images'][0]['x'],-120)
        for ident in ('../escape','0'*31,'g'*32):
            with self.subTest(ident=ident),self.assertRaises(ValueError):c.image_file(self.root,self.sid,ident)
        c.mark_closed(self.root,self.sid)
        with self.assertRaisesRegex(ValueError,'closed'):c.request_edit(self.root,self.sid,self.image_id,'test')
        self.assertTrue(c.image_file(self.root,self.sid,self.image_id)[0].exists())

class HTTPTests(unittest.TestCase):
    def setUp(self):
        StoreTests.setUp(self);(self.root/'core').mkdir();(self.root/'assets/design-canvas').mkdir(parents=True)
        (self.root/'assets/design-canvas/index.html').write_text('<html>Canvas</html>')
        for name in ('design_canvas.py','design_canvas_server.py'):shutil.copy2(ROOT/'core'/name,self.root/'core'/name)
        self.server=CanvasServer(self.root,self.sid);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base=self.server.origin
    def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join(3);StoreTests.tearDown(self)
    def http(self,path='/api/state',method='GET',data=None,token=True,origin=None,host=None):
        headers={'Host':host or '127.0.0.1:'+str(self.server.server_address[1])}
        if token:headers['Authorization']='Bearer '+self.server.secret
        if origin is not None:headers['Origin']=origin
        if data is not None:headers['Content-Type']='application/json'
        req=urlrequest.Request(self.base+path,headers=headers,method=method,data=None if data is None else json.dumps(data).encode())
        return urlrequest.urlopen(req,timeout=5)
    def test_real_http_rejects_unauthorized_foreign_origin_and_host(self):
        for kwargs in ({'token':False},{'origin':'https://foreign.example'},{'origin':'null'},{'host':'evil.example'}):
            with self.subTest(kwargs=kwargs),self.assertRaises(HTTPError) as error:self.http(**kwargs)
            self.assertEqual(error.exception.code,403)
        with self.http() as reply:
            text=reply.read().decode();self.assertNotIn(self.server.secret,text);self.assertNotIn(str(self.root),text)
            self.assertIsNone(reply.headers.get('Access-Control-Allow-Origin'))
        with self.http('/api/image/'+self.image_id) as reply:self.assertEqual(reply.read(),self.raw)
        with self.assertRaises(HTTPError):self.http('/api/image/../../token')
    def test_real_http_request_queue_and_layout_use_actual_store(self):
        with self.http('/api/request','POST',{'image_id':self.image_id,'prompt':'Add warm stone','region':{'x':0,'y':0,'width':3,'height':4}},origin=self.base) as reply:created=json.load(reply)
        self.assertEqual(created['request']['status'],'pending_current_client')
        self.assertNotIn(str(self.root),json.dumps(created))
        with self.http('/api/layout','POST',{'image_id':self.image_id,'x':120,'y':80},origin=self.base) as reply:self.assertTrue(json.load(reply)['ok'])
        self.assertEqual(c.state(self.root,self.sid)['images'][0]['x'],120)
        with self.assertRaises(HTTPError):self.http('/api/request','POST',{'image_id':self.image_id,'prompt':'x','script':'bad'})
    def test_listener_nonce_changes_are_detected_and_credentials_not_returned(self):
        c.atomic(self.location/'ready.json',self.server.ready);self.assertTrue(c.remote(self.root,self.sid)['ok'])
        changed={**self.server.ready,'instance_nonce':'b'*64};c.atomic(self.location/'ready.json',changed)
        with self.assertRaisesRegex(ValueError,'identity changed'):c.remote(self.root,self.sid)

class ToolTests(unittest.TestCase):
    def test_schema_disallows_scripts_invalid_regions_and_unconfirmed_completion(self):
        catalogue={r['name']:r for r in extension.tools()};self.assertEqual(len(catalogue),6)
        schema=catalogue['archjia_canvas_request']['inputSchema']
        base={'session_id':'a'*32,'image_id':'b'*32,'prompt':'Warm facade','confirmed':True}
        validate_arguments(base,schema)
        for change in ({'script':'evil'},{'region':{'x':-1,'y':0,'width':1,'height':1}}):
            with self.assertRaises(ValueError):validate_arguments({**base,**change},schema)
        with self.assertRaises(ValueError):validate_arguments({},catalogue['archjia_canvas_complete']['inputSchema'])
    def test_open_masks_url_token_from_native_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            secret='a'*64
            with mock.patch.object(c,'create',return_value='b'*32),mock.patch.object(c,'load',return_value=(Path(temp),{'application':'sketchup'})),mock.patch.object(c,'start'),mock.patch.object(c,'private_url',return_value='http://127.0.0.1:1234/#token='+secret),mock.patch.object(c,'token',return_value=secret):
                def native(*args):raise RuntimeError('Rejected http://127.0.0.1:1234/#token='+secret)
                result=extension.call('archjia_canvas_open',{'application':'sketchup','confirmed':True},{'root':Path(temp),'native_call':native})
                self.assertFalse(result['ok']);self.assertNotIn(secret,json.dumps(result));self.assertFalse(result['automatic_replay'])
    def test_real_detached_helper_starts_authenticates_and_closes_without_host(self):
        sid=c.create(ROOT,'rhino');location,_=c.load(ROOT,sid)
        try:
            c.start(ROOT,sid);health=c.remote(ROOT,sid)
            self.assertEqual(health['session_id'],sid);self.assertTrue(c.private_url(ROOT,sid).startswith('http://127.0.0.1:'))
            result=c.remote(ROOT,sid,'POST','/api/close',{});self.assertTrue(result['images_preserved'])
            time.sleep(.5);self.assertTrue(c.state(ROOT,sid)['closed'])
        finally:
            # Only this freshly created test-owned session is removed.
            self.assertEqual(location.parent,(ROOT/'jobs/design-canvas').resolve());self.assertEqual(location.name,sid)
            for attempt in range(10):
                try:shutil.rmtree(location);break
                except PermissionError:time.sleep(.1)

if __name__=='__main__':unittest.main()
