"""Isolated unit checks: no real downloads, package installs or service starts."""
import hashlib
import io
import importlib.util
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location('comfy_runtime_under_test', Path(__file__).resolve().parents[1]/'scripts/comfy_runtime.py')
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)

class ComfyRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='archjia-comfy-test-')
        self.root = Path(self.temp.name)
        self.source = self.root/'providers/comfyui'
        self.source.mkdir(parents=True)
        self.blobs = {name: ('# '+name+'\n').encode() for name in ('main.py','requirements.txt','LICENSE','nodes.py','folder_paths.py')}
        self.tree = {'sha': runtime.SHA, 'truncated': False, 'tree': [
            {'type':'blob','mode':'100644','path':path,'size':len(data),'sha':runtime._blob(data)} for path,data in self.blobs.items()]}
    def tearDown(self): self.temp.cleanup()
    def reader(self,url,**kwargs):
        if 'api.github.com' in url:return json.dumps(self.tree).encode()
        return self.blobs[url.rsplit('/',1)[1]]
    def test_blob_hash_is_git_object_hash_not_plain_content_hash(self):
        self.assertEqual(runtime._blob(b'hello\n'),'ce013625030ba8dba906f756967f9e9ca394464a')
        self.assertNotEqual(runtime._blob(b'hello\n'),hashlib.sha1(b'hello\n').hexdigest())

    def test_recipient_without_local_torch_fetches_verified_pinned_artifact(self):
        (self.source/'requirements.txt').write_text('torch\n')
        metadata=self.source/'.archjia';metadata.mkdir()
        (metadata/'resolved-wheels.json').write_text(json.dumps({'source_commit':runtime.SHA,'files':[]}))
        data=b'fixture wheel';name='torch-2.15.0-cp313-cp313-win_amd64.whl'
        artifact={'filename':name,'url':'https://files.pythonhosted.org/packages/'+name,'size':len(data),'digests':{'sha256':hashlib.sha256(data).hexdigest()}}
        calls=[]
        def download(specs,directory,**kwargs):
            calls.append((specs,kwargs));directory.mkdir(parents=True,exist_ok=True)
            for item in specs:(directory/item['filename']).write_bytes(data)
        with mock.patch.object(runtime,'download_source'),mock.patch.object(runtime,'runtime',return_value=self.root/'python.exe'),mock.patch.object(runtime.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps({'urls':[artifact]}).encode())),mock.patch.object(runtime,'download_wheels',side_effect=download),mock.patch.object(runtime.subprocess,'run') as pip:
            result=runtime.install(self.root)
        self.assertTrue(result['ok']);self.assertEqual(calls[0][0][0]['sha256'],artifact['digests']['sha256'])
        self.assertEqual(calls[0][1]['max_wheel_bytes'],512*1024*1024)
        self.assertEqual(pip.call_count,1)
        self.assertIn('--no-index',pip.call_args.args[0])

    def test_recipient_torch_hash_mismatch_prevents_install(self):
        name='torch-2.15.0-cp313-cp313-win_amd64.whl'
        artifact={'filename':name,'url':'https://files.pythonhosted.org/packages/'+name,'size':3,'digests':{'sha256':'0'*64}}
        def download(specs,directory,**kwargs):
            directory.mkdir(parents=True,exist_ok=True);(directory/name).write_bytes(b'bad')
        with mock.patch.object(runtime,'download_source'),mock.patch.object(runtime,'runtime',return_value=self.root/'python.exe'),mock.patch.object(runtime.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps({'urls':[artifact]}).encode())),mock.patch.object(runtime,'download_wheels',side_effect=download),mock.patch.object(runtime.subprocess,'run') as pip:
            with self.assertRaisesRegex(RuntimeError,'SHA256'):runtime.install(self.root)
        pip.assert_not_called()
    def test_source_fetch_verifies_files_and_resumes_without_network(self):
        result = runtime.download_source(self.root, reader=self.reader, workers=2)
        self.assertEqual(result['verified_files'],5)
        def forbidden(*a,**kw):raise AssertionError('Cached files must not download again')
        resumed = runtime.download_source(self.root, reader=forbidden, workers=2)
        self.assertEqual(resumed['cached'],5)
        manifest=json.loads((self.source/'archjia-source.json').read_text())
        self.assertFalse(manifest['complete_repository'])
        self.assertEqual(manifest['commit'],runtime.SHA)
    def test_modified_provider_source_is_preserved(self):
        runtime.download_source(self.root, reader=self.reader, workers=1)
        (self.source/'main.py').write_text('user edit')
        with self.assertRaisesRegex(RuntimeError,'preserved'):
            runtime.download_source(self.root, reader=self.reader, workers=1)
        self.assertEqual((self.source/'main.py').read_text(),'user edit')
    def test_bad_blob_is_not_published_or_marked_complete(self):
        def wrong(url,**kw):return json.dumps(self.tree).encode() if 'api.github.com' in url else b'wrong blob'
        with self.assertRaisesRegex(RuntimeError,'mismatch'):
            runtime.download_source(self.root, reader=wrong, workers=1)
        self.assertFalse((self.source/'archjia-source.json').exists())
        self.assertFalse((self.source/'main.py').exists())
    def test_unsafe_paths_and_incomplete_tree_are_rejected(self):
        for value in ('../outside.py','C:/bad.py','x/../bad.py','x\\bad.py','/bad.py'):
            with self.subTest(path=value),self.assertRaises(RuntimeError):runtime._source_path(self.source,value)
        with self.assertRaises(RuntimeError):runtime._select({'truncated':True,'tree':[]})
    def test_optional_large_tokenizers_and_test_data_are_explicitly_excluded(self):
        self.tree['tree'] += [
            {'type':'blob','mode':'100644','path':'tests/foo.py','size':1,'sha':'a'*40},
            {'type':'blob','mode':'100644','path':'comfy/large/tokenizer.json','size':runtime.MAX_SOURCE_FILE+1,'sha':'a'*40}]
        selected,excluded=runtime._select(self.tree)
        self.assertEqual(len(selected),5)
        self.assertEqual(len(excluded),2)
    def test_engine_requirements_keep_source_and_skip_media_bundles(self):
        original='torch\ncomfyui-frontend-package==1.0.0\ncomfyui-workflow-templates==1.0.0\ncomfyui-embedded-docs==1.0.0\n'
        (self.source/'requirements.txt').write_text(original)
        generated=runtime.engine_requirements(self.source).read_text()
        self.assertEqual((self.source/'requirements.txt').read_text(),original)
        self.assertIn('comfyui-frontend-package',generated)
        self.assertNotIn('comfyui-workflow-templates',generated)
        self.assertNotIn('comfyui-embedded-docs',generated)
    def test_parallel_wheel_ranges_are_sha_verified_and_reused(self):
        data=b'first'+b'x'*(1024*1024)+b'last'
        spec={'filename':'example-1.0-py3-none-any.whl','url':'https://files.pythonhosted.org/packages/example.whl','size':len(data),'sha256':hashlib.sha256(data).hexdigest()}
        directory=self.root/'wheels'
        seen=[]
        def read(url,start,end):seen.append((start,end));return data[start:end+1]
        runtime.download_wheels([spec],directory,reader=read,workers=2)
        self.assertEqual((directory/spec['filename']).read_bytes(),data)
        self.assertEqual(len(seen),2)
        def forbidden(*a):raise AssertionError('Verified wheel must be reused')
        runtime.download_wheels([spec],directory,reader=forbidden)
    def test_bad_wheel_hash_never_publishes_and_removes_partial(self):
        spec={'filename':'example-1.0-py3-none-any.whl','url':'https://files.pythonhosted.org/packages/example.whl','size':4,'sha256':'0'*64}
        directory=self.root/'wheels'
        with self.assertRaisesRegex(RuntimeError,'SHA256 mismatch'):
            runtime.download_wheels([spec],directory,reader=lambda *a:b'nope')
        self.assertEqual(list(directory.iterdir()),[])
    def test_wheel_redirect_hosts_and_traversal_are_refused(self):
        for name,url in [('../escape.whl','https://files.pythonhosted.org/x'),('safe.whl','https://untrusted.example/x')]:
            with self.subTest(name=name),self.assertRaisesRegex(RuntimeError,'specification'):
                runtime.download_wheels([{'filename':name,'url':url,'size':1,'sha256':'a'*64}],self.root/'wheels',reader=lambda *a:b'x')
    def test_status_separates_engine_health_from_missing_checkpoint(self):
        with mock.patch.object(runtime,'health',return_value={'ok':True,'status':'CONNECTED'}):
            result=runtime.status(self.root)
        self.assertEqual(result['model_status'],'MODEL_REQUIRED')
        self.assertEqual(result['checkpoints'],[])
    def test_pip_report_alone_cannot_claim_dependencies_installed(self):
        metadata=self.source/'.archjia';metadata.mkdir()
        (metadata/'pip-install-report.json').write_text('{"install":[]}')
        with mock.patch.object(runtime,'health',return_value={'ok':False,'status':'UNAVAILABLE'}):result=runtime.status(self.root)
        self.assertEqual(result['dependency_status'],'DEPENDENCIES_INCOMPLETE')
        self.assertFalse(result['runtime_site_present'])
    def test_cache_counts_only_correct_wheel_hashes(self):
        metadata=self.source/'.archjia';metadata.mkdir()
        wheels=self.root/'tools/wheels';wheels.mkdir(parents=True)
        (wheels/'good.whl').write_bytes(b'good');(wheels/'bad.whl').write_bytes(b'tampered')
        (metadata/'resolved-wheels.json').write_text(json.dumps({'files':[
            {'filename':'good.whl','sha256':hashlib.sha256(b'good').hexdigest()},
            {'filename':'bad.whl','sha256':hashlib.sha256(b'original').hexdigest()}]}))
        with mock.patch.object(runtime,'health',return_value={'ok':False,'status':'UNAVAILABLE'}):result=runtime.status(self.root)
        self.assertEqual(result['dependency_wheel_cache']['verified'],1)
        self.assertEqual(result['dependency_wheel_cache']['required_by_resolution'],2)
    def test_existing_healthy_service_is_not_replaced(self):
        with mock.patch.object(runtime,'health',return_value={'ok':True,'status':'CONNECTED'}),mock.patch.object(runtime.subprocess,'Popen') as popen:
            result=runtime.start(self.root)
        self.assertFalse(result['started_new_process'])
        popen.assert_not_called()
    def test_occupied_unknown_port_is_not_replaced(self):
        with mock.patch.object(runtime,'health',return_value={'ok':False}),mock.patch.object(runtime.socket,'socket') as socket,mock.patch.object(runtime.subprocess,'Popen') as popen:
            socket.return_value.connect_ex.return_value=0
            with self.assertRaisesRegex(RuntimeError,'occupied'):runtime.start(self.root)
        popen.assert_not_called()
    def test_start_uses_cpu_loopback_offline_and_hidden_process(self):
        (self.source/'main.py').write_text('# fake')
        fake_process=types.SimpleNamespace(pid=345,returncode=None,poll=lambda:None)
        with mock.patch.object(runtime,'runtime',return_value=self.root/'own-python.exe'),mock.patch.object(runtime,'health',side_effect=[{'ok':False},{'ok':True},{'ok':True,'status':'CONNECTED'}]),mock.patch.object(runtime.socket,'socket') as socket,mock.patch.object(runtime.subprocess,'Popen',return_value=fake_process) as popen:
            socket.return_value.connect_ex.return_value=111
            result=runtime.start(self.root,wait_seconds=1)
        command=popen.call_args.args[0]
        self.assertIn('--cpu',command)
        self.assertIn('--offline',command)
        self.assertEqual(command[command.index('--listen')+1],'127.0.0.1')
        self.assertIn('--disable-all-custom-nodes',command)
        self.assertEqual(popen.call_args.kwargs['env']['CUDA_VISIBLE_DEVICES'],'')
        self.assertTrue(result['started_new_process'])
        self.assertEqual(result['model_status'],'MODEL_REQUIRED')

if __name__=='__main__':unittest.main()
