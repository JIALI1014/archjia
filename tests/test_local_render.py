import contextlib,importlib.util,json,os,struct,sys,tempfile,unittest,zlib
from pathlib import Path
from unittest import mock
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent if HERE.name=='tests' else HERE.parents[1];sys.path.insert(0,str(ROOT))
if not (ROOT/'core/task_jobs.py').is_file():
 import core
 common_spec=importlib.util.spec_from_file_location('core.task_jobs',HERE/'core/task_jobs.py');common=importlib.util.module_from_spec(common_spec);common_spec.loader.exec_module(common);sys.modules['core.task_jobs']=common;core.task_jobs=common
BACKEND=ROOT/'extensions/local_render.py' if (ROOT/'extensions/local_render.py').is_file() else HERE/'local_render.py'
spec=importlib.util.spec_from_file_location('staged_local_render',BACKEND);renderer=importlib.util.module_from_spec(spec);spec.loader.exec_module(renderer)

def small_png(width=64,height=64):
 def chunk(kind,body):return struct.pack('>I',len(body))+kind+body+struct.pack('>I',zlib.crc32(kind+body)&0xffffffff)
 raw=b''.join(b'\0'+bytes((row%256,120,200))*width for row in range(height))
 return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')

class LocalRendererTests(unittest.TestCase):
 @contextlib.contextmanager
 def managed_fixture(self,base):
  from scripts import managed_install
  from core import managed_runtime
  home=base/'managed';root=home/'versions'/('a'*24);root.mkdir(parents=True);data=home/'data';data.mkdir()
  managed_install.atomic(root/'package-manifest.json',{'schema_version':'archjia-distribution/1','product':'ArchJIA','files':[]});digest=renderer.sha(root/'package-manifest.json')
  managed_install.atomic(home/'managed.json',{'schema_version':managed_runtime.SCHEMA,'root':str(home),'slots':{root.name:{'manifest_sha256':digest}}})
  managed_install.atomic(root/'managed-slot.json',{'schema_version':'archjia-managed-slot/1','installation':str(home),'slot':root.name,'manifest_sha256':digest})
  managed_install.atomic(data/'managed-data.json',{'schema_version':'archjia-managed-data/1','installation':str(home),'not_an_executable_project':True})
  active={'schema_version':'archjia-managed-active/1','slot':root.name,'generation':'b'*32,'disabled':False};managed_install.atomic(home/'active.json',active)
  links=[]
  for name,target in (('config',data/'config'),('jobs',data/'jobs'),('state/native',data/'state/native')):managed_install.link(root/name,target);links.append(root/name)
  managed_install.atomic(data/'state/native/bridge.json',{'protocol':'archjia.bridge/1'});(data/'state/native/bridge-token').write_bytes(b'a'*64)
  gate=data/'state/native/managed-gate.json';managed_install.atomic(gate,managed_runtime.pending(root,active['generation'],(data/'state/native/bridge.json').read_bytes()))
  try:yield root,data,gate,managed_install,managed_runtime
  finally:
   for link in links:
    if managed_runtime.linked(link):self.assertTrue(link.resolve().is_relative_to(base));managed_install.unlink(link)
 def test_registered_managed_jobs_maps_to_stable_data_and_keeps_native_pending(self):
  with tempfile.TemporaryDirectory() as directory:
   base=Path(directory).resolve()
   with self.managed_fixture(base) as (root,data,gate,managed,native):
    before=gate.read_bytes();_,layout=self.task_fixture(root);source,evidence=renderer.selected_layout(root,{'layout_result_path':layout['result_path'],'candidate_id':1})
    self.assertTrue(source['elements']);self.assertTrue(Path(evidence['path']).is_relative_to(data/'jobs'))
    exe=base/'blender.exe';exe.write_bytes(b'fixture');process=mock.Mock(pid=42);process.wait.side_effect=renderer.subprocess.TimeoutExpired('private-render',10)
    with mock.patch.object(renderer.subprocess,'Popen',return_value=process):result=renderer.submit(root,{'blender_executable':str(exe),'timeout_seconds':10},probe=True)
    self.assertTrue(Path(result['job_path']).is_relative_to(data/'jobs/local-render'));self.assertFalse(Path(result['job_path']).is_relative_to(root));self.assertEqual(gate.read_bytes(),before);self.assertEqual(native.status(root,'blender')['state'],'pending');self.assertFalse(result['native_gate_clearance_granted'])
    self.assertEqual(renderer.job_path(root,Path(layout['result_path'])),Path(layout['result_path']).resolve())
 def test_managed_redirect_tampering_is_not_a_portable_escape(self):
  with tempfile.TemporaryDirectory() as directory:
   base=Path(directory).resolve()
   with self.managed_fixture(base) as (root,data,gate,managed,native):
    foreign=base/'foreign';foreign.mkdir();sentinel=foreign/'user-model.blend';sentinel.write_bytes(b'preserve')
    managed.unlink(root/'jobs');managed.link(root/'jobs',foreign)
    with mock.patch.object(renderer.subprocess,'Popen') as process:result=renderer.call(renderer.NAMES[0],{}, {'root':str(root)})
    process.assert_not_called();self.assertFalse(result['ok']);self.assertFalse(result['ready']);self.assertEqual(sentinel.read_bytes(),b'preserve');self.assertEqual(list(foreign.iterdir()),[sentinel])
 def test_inactive_managed_slot_stable_data_root_and_invalid_gate_cannot_serve(self):
  with tempfile.TemporaryDirectory() as directory:
   base=Path(directory).resolve()
   with self.managed_fixture(base) as (root,data,gate,managed,native):
    active=managed.read(root.parent.parent/'active.json');active['disabled']=True;managed.atomic(root.parent.parent/'active.json',active)
    for candidate in (root,data):
     with mock.patch.object(renderer.subprocess,'Popen') as process:result=renderer.call(renderer.NAMES[0],{}, {'root':str(candidate)})
     process.assert_not_called();self.assertFalse(result['ok'])
    active['disabled']=False;managed.atomic(root.parent.parent/'active.json',active);gate.write_bytes(b'{"schema_version":"broken"}')
    with mock.patch.object(renderer.subprocess,'Popen') as process:result=renderer.call(renderer.NAMES[0],{}, {'root':str(root)})
    process.assert_not_called();self.assertFalse(result['ok']);self.assertEqual(list((data/'jobs').iterdir()),[])
 def test_portable_jobs_redirect_and_managed_nested_redirect_are_rejected(self):
  from scripts import managed_install
  with tempfile.TemporaryDirectory() as directory:
   base=Path(directory).resolve();portable=base/'portable';portable.mkdir();foreign=base/'foreign';foreign.mkdir();managed_install.link(portable/'jobs',foreign)
   try:
    with self.assertRaises(ValueError):renderer.project_info(portable)
   finally:managed_install.unlink(portable/'jobs')
   with self.managed_fixture(base) as (root,data,gate,managed,native):
    nested=data/'jobs/nested';managed.link(nested,foreign)
    try:
     with self.assertRaises(ValueError):renderer.job_path(root,root/'jobs/nested/result.json')
     with self.assertRaises(ValueError):renderer.job_path(root,root/'jobs/../config/private.json')
    finally:managed.unlink(nested)
 def task_fixture(self,root):
  import extensions
  path=ROOT/'extensions/task_layout.py' if (ROOT/'extensions/task_layout.py').is_file() else HERE/'geometry/extensions/task_layout.py';spec=importlib.util.spec_from_file_location('extensions.task_layout',path);task=importlib.util.module_from_spec(spec);spec.loader.exec_module(task)
  sys.modules['extensions.task_layout']=task;extensions.task_layout=task
  request=ROOT/'examples/task-layout-request.json' if (ROOT/'examples/task-layout-request.json').is_file() else HERE/'geometry/examples/task-layout-request.json'
  result=task.call('archjia_task_layout_generate',{'request_path':str(request)},{'root':str(root)})
  self.assertTrue(result['ok']);return task,result
 def test_polygon_route_rebuilds_walls_from_validated_request_not_cached_source(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);task,result=self.task_fixture(root);source,evidence=renderer.selected_layout(root,{'layout_result_path':result['result_path'],'candidate_id':1})
   expected=task.build_shell(result['request'],result['candidates'][0])['source']
   self.assertEqual(len(source['elements']),len(expected['elements']));self.assertEqual(evidence['layout_family'],'task-polygon')
   path=Path(result['result_path']);raw=json.loads(path.read_text(encoding='utf-8'));raw['candidates'][0]['rooms'][0]['x_mm']=1000000;raw['candidates'][0]['validation']={'ok':True};path.write_text(json.dumps(raw),encoding='utf-8')
   with self.assertRaises(ValueError):renderer.selected_layout(root,{'layout_result_path':str(path),'candidate_id':1})
 def test_polygon_route_does_not_invent_massing_adapter(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);_,result=self.task_fixture(root)
   with self.assertRaisesRegex(ValueError,'only validated shell'):renderer.selected_layout(root,{'layout_result_path':result['result_path'],'candidate_id':1,'geometry':'massing'})
 def test_fixed_settings_reject_bool_overflow_and_external_engine(self):
  for args in ({'width':True},{'height':1025},{'samples':0},{'samples':33}):
   with self.assertRaises(ValueError):renderer.settings(args)
  self.assertEqual(renderer.settings({'engine':'unsafe'})['engine'],'CYCLES')
 def test_arbitrary_blend_json_script_and_external_result_paths_are_refused(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)
   for name in ('model.blend','script.py','boxes.json','result.json'):
    path=root/name;path.write_text('{}')
    with self.assertRaises(ValueError):renderer.selected_layout(root,{'layout_result_path':str(path),'candidate_id':1})
 def test_png_verifies_pixels_crc_and_declared_size(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'image.png';path.write_bytes(small_png())
   self.assertTrue(renderer.png(path,64,64)['pixels_decoded'])
   with self.assertRaises(ValueError):renderer.png(path,65,64)
   raw=bytearray(path.read_bytes());raw[-6]^=1;path.write_bytes(raw)
   with self.assertRaises(ValueError):renderer.png(path,64,64)
 def test_unconfirmed_render_does_not_start_process_or_make_jobs(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)
   with mock.patch.object(renderer.subprocess,'Popen') as process:
    result=renderer.call(renderer.NAMES[1],{'confirmed':False},{'root':str(root)})
   process.assert_not_called();self.assertFalse(result['ok']);self.assertEqual(list(root.iterdir()),[])
 def test_job_id_and_changed_worker_are_refused(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)
   with self.assertRaises(ValueError):renderer.inspect_job(root,'../bad')
   job=root/'jobs/local-render'/('a'*32);job.mkdir(parents=True);renderer.atomic(job/'scene-input.json',{'settings':renderer.settings({})});(job/'render-worker.py').write_text('fixed')
   renderer.atomic(job/'job-status.json',{'input_sha256':renderer.sha(job/'scene-input.json'),'worker_sha256':'0'*64})
   with self.assertRaisesRegex(ValueError,'inputs changed'):renderer.inspect_job(root,'a'*32)
 def test_timeout_records_unknown_without_killing_or_replaying_private_process(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);exe=root/'blender.exe';exe.write_bytes(b'fixture')
   process=mock.Mock(pid=42);process.wait.side_effect=renderer.subprocess.TimeoutExpired('private-render',10)
   with mock.patch.object(renderer.subprocess,'Popen',return_value=process) as start:
    result=renderer.submit(root,{'blender_executable':str(exe),'timeout_seconds':10},probe=True)
   self.assertEqual(start.call_count,1);process.kill.assert_not_called();process.terminate.assert_not_called();self.assertEqual(result['state'],'UNKNOWN');self.assertFalse(result['automatic_replay'])
 def test_preflight_cannot_claim_ready_when_image_or_executable_is_missing(self):
  with tempfile.TemporaryDirectory() as directory:
   with mock.patch.object(renderer.shutil,'which',return_value=None):result=renderer.preflight(Path(directory),{})
   self.assertFalse(result['ok']);self.assertFalse(result['ready'])
 def test_failure_to_commit_started_process_returns_unknown_and_never_replays(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);exe=root/'blender.exe';exe.write_bytes(b'fixture');process=mock.Mock(pid=42);original=renderer.atomic
   def write(path,value):
    if Path(path).name=='job-status.json' and value.get('state')=='SUBMITTED':raise OSError('injected post-submit disk failure')
    return original(path,value)
   with mock.patch.object(renderer,'atomic',side_effect=write),mock.patch.object(renderer.subprocess,'Popen',return_value=process) as start:
    result=renderer.submit(root,{'blender_executable':str(exe)},probe=True)
   self.assertEqual(result['state'],'UNKNOWN');self.assertEqual(result['process_id'],42);self.assertFalse(result['automatic_replay']);self.assertEqual(start.call_count,1);process.wait.assert_not_called()

if __name__=='__main__':unittest.main()
