"""Temporary-project checks for update boundaries, rollback and evidence integrity."""
import hashlib,importlib.util,json,sys,tempfile,unittest,zipfile
from unittest import mock
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from core import evidence
import maintenance,lifecycle

class MaintenanceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-maintenance-');self.root=Path(self.temp.name)/'project';self.root.mkdir()
        (self.root/'core').mkdir();(self.root/'core/value.py').write_text('old')
    def tearDown(self):self.temp.cleanup()

    def package(self,files):
        package=Path(self.temp.name)/'update.zip'
        manifest={'schema_version':'archjia-update/1','version':'test','files':{k:hashlib.sha256(v).hexdigest() for k,v in files.items()}}
        with zipfile.ZipFile(package,'w') as archive:
            archive.writestr('archjia-update.json',json.dumps(manifest))
            for name,data in files.items():archive.writestr(name,data)
        return package,hashlib.sha256(package.read_bytes()).hexdigest()

    def test_review_apply_and_existing_file_rollback(self):
        package,digest=self.package({'core/value.py':b'new'})
        review,_=maintenance.inspect_update(self.root,package,digest)
        self.assertFalse(review['source_identity_verified']);self.assertEqual((self.root/'core/value.py').read_text(),'old')
        applied=maintenance.apply_update(self.root,package,digest,True)
        self.assertEqual((self.root/'core/value.py').read_text(),'new')
        lifecycle.rollback(applied['snapshot']['snapshot_id'],self.root)
        self.assertEqual((self.root/'core/value.py').read_text(),'old')

    def test_update_rejects_escape_runtime_and_case_collision(self):
        for files in ({'../outside.py':b'bad'},{'runtime/python/python.exe':b'bad'},{'core/Value.py':b'a','core/value.py':b'b'}):
            package,digest=self.package(files)
            with self.assertRaises(Exception):maintenance.inspect_update(self.root,package,digest)
        self.assertEqual((self.root/'core/value.py').read_text(),'old')

    def test_update_confirmation_and_digest_are_required(self):
        package,digest=self.package({'core/value.py':b'new'})
        with self.assertRaises(ValueError):maintenance.apply_update(self.root,package,digest,False)
        with self.assertRaises(ValueError):maintenance.apply_update(self.root,package,'0'*64,True)

    def test_evidence_exact_hash_and_path_tampering(self):
        folder=self.root/'evidence';evidence.init(folder,'Example authority','2026-11-20')
        source=Path(self.temp.name)/'reference.txt';source.write_text('source article 1')
        record=evidence.attach(folder,source,'https://example.gov/rule','Example authority','Article 1','rule-1','Example rule','2026-11-20')
        check=evidence.verify(folder);self.assertTrue(check['ok']);self.assertFalse(check['legal_compliance_verified'])
        (folder/record['path']).write_text('changed');self.assertFalse(evidence.verify(folder)['ok'])
        data=evidence.load(folder);data['sources'][0]['path']='../core/value.py';evidence.write(folder,data)
        self.assertFalse(evidence.verify(folder)['ok'])

    def test_evidence_host_must_be_explicit_without_network(self):
        folder=self.root/'evidence';evidence.init(folder,'Example','2026-11-20')
        with self.assertRaises(ValueError):evidence.fetch(folder,'http://example.gov/rule','Example','1',['example.gov'])
        with self.assertRaises(ValueError):evidence.fetch(folder,'https://different.gov/rule','Example','1',['example.gov'])

    def test_repair_default_does_not_deploy_excluded_revit(self):
        from scripts import connect_hosts
        with mock.patch.object(sys,'argv',['maintenance.py','--action','repair']), mock.patch.object(maintenance,'ROOT',self.root), mock.patch.object(maintenance.subprocess,'run') as setup, mock.patch.object(connect_hosts,'deploy',return_value={'ok':True,'exit_code':2}) as deploy:
            result=maintenance.main()
        self.assertTrue(result['ok'])
        setup.assert_called_once()
        requested=deploy.call_args.args[0]
        self.assertEqual(set(requested),{'sketchup','rhino','blender','cad'})
        self.assertNotIn('revit',requested)
        self.assertEqual(result['exit_code'],2)

if __name__=='__main__':unittest.main()
