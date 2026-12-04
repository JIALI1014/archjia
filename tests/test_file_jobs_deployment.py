"""File-job integrity and deployment decisions, independent of host mocks."""
import json,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from scripts import cad_file_job as j,rhino_job
import connect_hosts,install_bridge

class FileJobTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.source=self.root/'input.dxf';self.source.write_bytes(b'0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n')
 def tearDown(self):self.tmp.cleanup()
 def prepare(self):return j.prepare(self.source,self.root)
 def test_mutated_source_refused_before_engine_launch(self):
  p=self.prepare();self.source.write_bytes(b'changed')
  with mock.patch.object(j,'verify_executable') as verify:
   with self.assertRaisesRegex(ValueError,'source or script changed'):j.run(p['manifest_path'],p['sha256'],'unused',True,root=self.root)
   verify.assert_not_called()
 def test_existing_output_and_changed_script_preserved(self):
  p=self.prepare();f=Path(p['manifest_path']).parent;(f/'model.dwg').write_bytes(b'user file')
  with self.assertRaisesRegex(ValueError,'output already exists'):j.run(p['manifest_path'],p['sha256'],'unused',True,root=self.root)
  self.assertEqual((f/'model.dwg').read_bytes(),b'user file')
  Path(p['script_path']).write_text('(dangerous)')
  with self.assertRaisesRegex(ValueError,'source or script changed'):j.run(p['manifest_path'],p['sha256'],'unused',True,root=self.root)
 def test_exit_zero_cannot_replace_missing_native_artifacts_and_no_replay(self):
  p=self.prepare();child=mock.Mock(pid=123);child.wait.return_value=0
  with mock.patch.object(j,'inspect_artifacts',return_value={'ok':True}),mock.patch.object(j,'verify_executable',return_value={'path':'unused'}),mock.patch.object(j.subprocess,'Popen',return_value=child):
   r=j.run(p['manifest_path'],p['sha256'],'unused',True,root=self.root);self.assertFalse(r['ok']);self.assertEqual(r['artifacts'],[])
   with self.assertRaises(FileExistsError):j.run(p['manifest_path'],p['sha256'],'unused',True,root=self.root)
 def test_absent_hosts_are_skipped_without_profile_mutation(self):
  inventory={'hosts':{h:{'installed':False} for h in connect_hosts.HOSTS}}
  with mock.patch.object(install_bridge,'install_sketchup') as install:
   r=connect_hosts.deploy(connect_hosts.HOSTS,self.root,inventory=inventory);self.assertTrue(r['ok']);self.assertTrue(all(x['skipped'] for x in r['deployments'].values()));install.assert_not_called()
 def test_foreign_owned_entry_is_never_overwritten(self):
  f=self.root/'start.py';f.write_text('foreign')
  with self.assertRaisesRegex(ValueError,'preserved for review'):install_bridge._install_owned('rhino','8.0',f,'new')
  self.assertEqual(f.read_text(),'foreign')
 def test_rhino_job_is_bound_and_preparation_is_not_execution(self):
  sys.path.insert(0,str(ROOT/'tests'));from test_architecture_workflow import model
  source=self.root/'building.json';source.write_text(json.dumps(model()))
  identity={'process_id':123,'document_runtime_serial_number':456,'path':str(self.root/'private.3dm')}
  r=rhino_job.prepare(source,self.root/'job.py',identity,{'model_path':str(self.root/'copy.3dm'),'named_views':['front','axon'],'captures':[{'view':'current','output_path':str(self.root/'current.png')}]})
  self.assertFalse(r['host_executed']);script=Path(r['script_path']).read_text();compile(script,'rhino-job','exec')
  self.assertLess(script.index('Intended Rhino document changed'),script.index('semantic architecture'))
  self.assertFalse((self.root/'copy.3dm').exists());self.assertIn('expected_document_runtime_serial_number',Path(r['manifest_path']).read_text())
  with self.assertRaises(ValueError):rhino_job.prepare(source,self.root/'other.py',dict(identity,path=''))

if __name__=='__main__':unittest.main()
