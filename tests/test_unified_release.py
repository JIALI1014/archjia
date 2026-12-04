import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import release

class UnifiedReleaseTests(unittest.TestCase):
 def test_source_freeze_cannot_be_reused_after_edit(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);(root/'core').mkdir();source=root/'core/native.py';source.write_bytes(b'accepted')
   receipt=root/'regression.json';receipt.write_text(json.dumps({'ok':True,'returncode':0,'tests':7,'skipped':0,'source_files_changed_during_run':[],'code_source_sha256':'a'*64,'sources':{'core/native.py':release.sha(source)}}))
   self.assertEqual(release.evidence_from_receipt(root,receipt,'0.4.3-preview')['code_tests']['tests'],7)
   source.write_bytes(b'changed')
   with self.assertRaisesRegex(ValueError,'changed after'):release.evidence_from_receipt(root,receipt,'0.4.3-preview')
   source.write_bytes(b'accepted');(root/'core/new.py').write_bytes(b'new untested code')
   with self.assertRaisesRegex(ValueError,'inventory changed'):release.evidence_from_receipt(root,receipt,'0.4.3-preview')
 def test_failed_regression_cannot_build(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);receipt=root/'receipt.json';receipt.write_text('{"ok": false}')
   with mock.patch.object(release.builder,'build') as build:
    with self.assertRaises(ValueError):release.run(root/'new',receipt,root)
   build.assert_not_called()

if __name__=='__main__':unittest.main()
