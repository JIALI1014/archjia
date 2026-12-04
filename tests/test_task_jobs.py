"""New task outputs: ordinary portable jobs or a verified active managed slot."""
import hashlib,importlib.util,json,os,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];SOURCE=ROOT/'core/task_jobs.py'
spec=importlib.util.spec_from_file_location('tested_task_jobs',SOURCE);jobs=importlib.util.module_from_spec(spec);spec.loader.exec_module(jobs)
PROJECT=next(p for p in Path(__file__).resolve().parents if (p/'scripts/managed_install.py').is_file());sys.path.insert(0,str(PROJECT/'scripts'))
import managed_install as managed
from core import managed_runtime

def write(path,value):
 path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding='utf-8')

class TaskJobTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory(prefix='archjia-task-jobs-');self.root=Path(self.tmp.name).resolve();self.links=[]
 def tearDown(self):
  for link in reversed(self.links):
   if managed_runtime.linked(link):
    self.assertTrue(link.resolve().is_relative_to(self.root));managed.unlink(link)
  self.tmp.cleanup()
 def link(self,path,target):
  managed.link(path,target);self.links.append(path)
 def fixture(self):
  base=self.root/'Managed';data=base/'data';active=base/'versions'/('a'*24);inactive=base/'versions'/('b'*24)
  for name in ('config','jobs','state/native'):(data/name).mkdir(parents=True,exist_ok=True)
  write(data/'managed-data.json',{'schema_version':'archjia-managed-data/1'})
  manifest=b'{"fixture": true}';digest=hashlib.sha256(manifest).hexdigest()
  for slot in (active,inactive):
   (slot/'state').mkdir(parents=True);(slot/'package-manifest.json').write_bytes(manifest)
   write(slot/'managed-slot.json',{'schema_version':'archjia-managed-slot/1','installation':str(base),'slot':slot.name,'manifest_sha256':digest})
   for name in ('config','jobs','state/native'):self.link(slot/name,data/name)
  write(base/'managed.json',{'schema_version':'archjia-managed-installation/1','root':str(base),'slots':{slot.name:{'manifest_sha256':digest} for slot in (active,inactive)}})
  write(base/'active.json',{'schema_version':'archjia-managed-active/1','slot':active.name,'generation':'c'*32,'disabled':False})
  self.assertTrue(managed_runtime.identity(active)['is_active'])
  return base,data,active,inactive
 def test_portable_new_output_and_safe_path(self):
  project=self.root/'portable';project.mkdir();created=jobs.new_job(project,'task-layout')
  self.assertEqual(created.parent,project/'jobs/task-layout');self.assertEqual(jobs.job_path(project,created/'result.json'),created/'result.json');self.assertRegex(created.name,'^[0-9a-f]{32}$')
  with self.assertRaises(ValueError):jobs.job_path(project,self.root/'foreign/result.json')
  for category in ('../escape','a/b','A','.',True):
   with self.assertRaises(ValueError):jobs.new_job(project,category)
 def test_portable_jobs_redirect_refused_without_external_writes(self):
  project=self.root/'portable';foreign=self.root/'foreign';project.mkdir();foreign.mkdir();self.link(project/'jobs',foreign)
  with self.assertRaisesRegex(ValueError,'redirect'):jobs.new_job(project,'task-layout')
  self.assertEqual(list(foreign.iterdir()),[])
 def test_redirected_parent_and_bucket_are_refused(self):
  real=self.root/'real';real.mkdir();alias=self.root/'alias';self.link(alias,real)
  with self.assertRaisesRegex(ValueError,'redirect'):jobs.new_job(alias,'task-layout')
  project=self.root/'portable';(project/'jobs').mkdir(parents=True);foreign=self.root/'foreign';foreign.mkdir();self.link(project/'jobs/task-layout',foreign)
  with self.assertRaisesRegex(ValueError,'redirect'):jobs.new_job(project,'task-layout')
  self.assertEqual(list(foreign.iterdir()),[])
 def test_active_managed_maps_three_verified_redirects_to_stable_jobs(self):
  base,data,active,inactive=self.fixture();created=jobs.new_job(active,'task-layout')
  self.assertEqual(created.parent,data/'jobs/task-layout');(created/'result.json').write_text('result',encoding='utf-8')
  alias=active/'jobs/task-layout'/created.name/'result.json'
  self.assertEqual(jobs.job_path(active,alias),created/'result.json');self.assertEqual(jobs.job_path(active,created/'result.json'),created/'result.json')
  self.assertFalse(any((active/name).is_file() for name in ('jobs/task-layout','result.json')))
 def test_inactive_disabled_data_and_base_roots_fail_before_output(self):
  base,data,active,inactive=self.fixture()
  for root in (inactive,data,data/'jobs',base):
   with self.subTest(root=root),self.assertRaises(ValueError):jobs.new_job(root,'task-layout')
  state=json.loads((base/'active.json').read_text());state['disabled']=True;write(base/'active.json',state)
  with self.assertRaisesRegex(ValueError,'Inactive'):jobs.new_job(active,'task-layout')
  self.assertEqual(list((data/'jobs').iterdir()),[])
 def test_wrong_managed_redirect_never_becomes_portable(self):
  base,data,active,inactive=self.fixture();wrong=self.root/'foreign';wrong.mkdir();managed.unlink(active/'config');self.link(active/'config',wrong)
  with self.assertRaisesRegex(ValueError,'redirect changed'):jobs.new_job(active,'task-layout')
  self.assertEqual(list((data/'jobs').iterdir()),[]);self.assertEqual(list(wrong.iterdir()),[])
 def test_additional_redirect_inside_managed_jobs_is_refused(self):
  base,data,active,inactive=self.fixture();foreign=self.root/'foreign';foreign.mkdir();self.link(data/'jobs/task-layout',foreign)
  with self.assertRaisesRegex(ValueError,'redirect'):jobs.new_job(active,'task-layout')
  self.assertEqual(list(foreign.iterdir()),[])
 def test_redirected_native_parent_is_not_covered_by_leaf_exceptions(self):
  base,data,active,inactive=self.fixture();external=self.root/'external-state';external.mkdir()
  managed.unlink(active/'state/native');(active/'state').rmdir();self.link(external/'native',data/'state/native');self.link(active/'state',external)
  # identity validates the three leaves; the task helper additionally requires
  # the native leaf's state parent to remain inside the ordinary slot.
  self.assertTrue(managed_runtime.identity(active)['is_active'])
  with self.assertRaisesRegex(ValueError,'redirect'):jobs.new_job(active,'task-layout')
  self.assertEqual(list((data/'jobs').iterdir()),[])
 def test_data_marker_removal_does_not_downgrade_to_portable(self):
  base,data,active,inactive=self.fixture();(data/'managed-data.json').unlink()
  with self.assertRaisesRegex(ValueError,'Stable managed data'):jobs.new_job(data,'task-layout')
  self.assertEqual(list((data/'jobs').iterdir()),[])
 def test_parent_traversal_never_normalized_away(self):
  project=self.root/'portable';project.mkdir()
  with self.assertRaises(ValueError):jobs.job_path(project,project/'jobs/../foreign.json')
  with self.assertRaises(ValueError):jobs.jobs_root(project/'..'/'portable')

if __name__=='__main__':unittest.main()
