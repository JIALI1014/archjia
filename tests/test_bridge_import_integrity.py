"""Owned imports leave host bytecode preferences intact; runtime proofs bind helpers."""
import json,os,shutil,subprocess,sys,tempfile,types,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core import relocation

class BridgeImportIntegrityTests(unittest.TestCase):
 def run_child(self,root,source):
  env={k:v for k,v in os.environ.items() if k not in ('PYTHONDONTWRITEBYTECODE','PYTHONPYCACHEPREFIX')};env['PYTHONIOENCODING']='utf-8'
  process=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-c',source,str(root)],cwd=str(root),capture_output=True,env=env,timeout=25)
  self.assertEqual(process.returncode,0,process.stderr.decode('utf-8',errors='replace'));return json.loads(process.stdout)
 def copy_bridge(self,root,host):
  for relative in ('bridges/python_transport.py','bridges/'+host+'/bridge.py')+ (('bridges/blender/semantic.py',) if host=='blender' else ()):
   target=root/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/relative,target)
 def test_direct_blender_and_rhino_imports_restore_both_original_flags_without_payload_cache(self):
  for host in ('blender','rhino'):
   for original in (False,True):
    with self.subTest(host=host,original=original),tempfile.TemporaryDirectory(prefix='archjia-bytecode-') as folder:
     root=Path(folder);self.copy_bridge(root,host)
     source="import sys,json,types;from pathlib import Path;r=Path(sys.argv[1]);sys.dont_write_bytecode="+str(original)+";p=r/'bridges/"+host+"/bridge.py';m=types.ModuleType('owned_bridge');m.__file__=str(p);exec(compile(p.read_text(encoding='utf-8'),str(p),'exec'),m.__dict__);print(json.dumps({'restored':sys.dont_write_bytecode is "+str(original)+",'caches':[str(p) for p in r.rglob('*.pyc')]}))"
     result=self.run_child(root,source);self.assertTrue(result['restored']);self.assertEqual(result['caches'],[])
 def test_failed_owned_import_restores_host_flag_and_leaves_no_partial_cache(self):
  with tempfile.TemporaryDirectory(prefix='archjia-bytecode-failure-') as folder:
   root=Path(folder);self.copy_bridge(root,'blender');(root/'bridges/blender/semantic.py').write_text("raise RuntimeError('owned dependency failure')\n",encoding='utf-8')
   source="""import sys,json,types
from pathlib import Path
r=Path(sys.argv[1]);sys.dont_write_bytecode=False;p=r/'bridges/blender/bridge.py';m=types.ModuleType('owned_bridge');m.__file__=str(p)
try:exec(compile(p.read_text(encoding='utf-8'),str(p),'exec'),m.__dict__)
except RuntimeError as error:message=str(error)
else:raise AssertionError('fault did not execute')
print(json.dumps({'error':message,'restored':sys.dont_write_bytecode is False,'caches':[str(p) for p in r.rglob('*.pyc')]}))
"""
   result=self.run_child(root,source);self.assertEqual(result['error'],'owned dependency failure');self.assertTrue(result['restored']);self.assertEqual(result['caches'],[])
 def test_rhino_bootstrap_success_and_failure_restore_import_policy_without_caches(self):
  for fails in (False,True):
   for original in (False,True):
    with self.subTest(fails=fails,original=original),tempfile.TemporaryDirectory(prefix='archjia-bootstrap-bytecode-') as folder:
     root=Path(folder);bridge=root/'bridges/rhino';bridge.mkdir(parents=True);shutil.copy2(ROOT/'bridges/rhino/bootstrap.py',bridge/'bootstrap.py')
     (bridge/'owned_fixture.py').write_text('VALUE=1\n',encoding='utf-8')
     code="import sys,os\nsys.path.insert(0,os.path.dirname(__file__))\nimport owned_fixture\ndef start(path):return {'started':True}\ndef stop():pass\n"
     if fails:code+="raise RuntimeError('bootstrap owned failure')\n"
     (bridge/'bridge.py').write_text(code,encoding='utf-8')
     source="""import sys,json,types
from pathlib import Path
r=Path(sys.argv[1]);sys.dont_write_bytecode=ORIGINAL;p=r/'bridges/rhino/bootstrap.py';m=types.ModuleType('owned_bootstrap');m.__file__=str(p);exec(compile(p.read_text(encoding='utf-8'),str(p),'exec'),m.__dict__)
failed=False
try:result=m.load(str(r),sticky={})
except RuntimeError:failed=True
print(json.dumps({'failed':failed,'restored':sys.dont_write_bytecode is ORIGINAL,'caches':[str(p) for p in r.rglob('*.pyc')]}))
""".replace('ORIGINAL',str(original))
     result=self.run_child(root,source);self.assertEqual(result['failed'],fails);self.assertTrue(result['restored']);self.assertEqual(result['caches'],[])
 def test_runtime_proof_refuses_either_stale_semantic_function_even_with_new_bridge_and_transport(self):
  with tempfile.TemporaryDirectory(prefix='archjia-semantic-proof-') as folder:
   root=Path(folder);native=root/'state/native';native.mkdir(parents=True);token='a'*64
   cfg={'token_file':str(native/'bridge-token'),'script_roots':[str(root)]};(native/'bridge.json').write_bytes(relocation.encoded(cfg));(native/'bridge-token').write_text(token)
   identity={'process_id':os.getpid(),'document_key':'d'*64};spec={'host':'blender','root':str(root),'expected':identity,'credential_sha256':relocation.digest(token.encode()),'nonce':'nonce'}
   def function(path):
    scope={};exec(compile('def f(*args):return None\n',str(path),'exec'),scope);return scope['f']
   module=types.SimpleNamespace(__file__=str(root/'bridges/blender/bridge.py'),dispatch=function(root/'bridges/blender/bridge.py'),identity=lambda:identity,_server=types.SimpleNamespace(config=cfg,token=token))
   bridge=types.ModuleType('bpy');bridge.app=types.SimpleNamespace(driver_namespace={'ArchJIA.Native.Blender':module});transport=types.SimpleNamespace(__file__=str(root/'bridges/python_transport.py'))
   current=function(root/'bridges/blender/semantic.py');old=function(root/'old-slot/bridges/blender/semantic.py');source=relocation.proof_source(spec)
   with mock.patch.dict(sys.modules,{'bpy':bridge,'python_transport':transport}):
    for compile_fn,mesh_fn in ((old,current),(current,old)):
     module.compile_model=compile_fn;module.prism_mesh=mesh_fn
     with self.assertRaisesRegex(RuntimeError,'semantic source'):exec(source,{})
    module.compile_model=current;module.prism_mesh=current;scope={};exec(source,scope);self.assertTrue(scope['ARCHJIA_RESULT']['runtime_root_verified'])
if __name__=='__main__':unittest.main()
