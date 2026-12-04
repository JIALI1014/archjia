"""Separate COM document evidence, installation evidence and file-engine status."""
import sys
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from cad_interactive_diagnostic import assess, com_document, server_executable
from core.native import NativeError


class CadInteractiveDiagnosticTests(unittest.TestCase):
    def test_windows_registration_is_data_not_a_command(self):
        self.assertEqual(server_executable('"F:\\CAD, local\\acad.exe" /Automation'),'F:\\CAD, local\\acad.exe')
        self.assertEqual(server_executable('D:\\CAD\\AutoCAD 2023\\acad.exe /Automation'),'D:\\CAD\\AutoCAD 2023\\acad.exe')
        self.assertIsNone(server_executable('powershell -Command anything'))
        self.assertIsNone(server_executable('bad\x00.exe'))

    def fixture(self, good_binary=True):
        identity={'process_id':321,'document_key':'a'*64,'mutation_ready':True}
        probe={'bridge_status':{'ok':True,'result':dict(identity,protocol='archjia.bridge/1')},
               'document_read':{'ok':True,'result':identity}}
        return assess([], [{'path':'F:/CAD/acad.exe','status':'Valid' if good_binary else 'HashMismatch'}],
                      [{'process_id':321,'path':'F:/CAD/acad.exe'}], probe)

    def test_document_and_matching_signed_binary_are_required(self):
        self.assertTrue(self.fixture()['modeling_ready'])
        bad=self.fixture(False)
        self.assertTrue(bad['com_document_ready'])
        self.assertFalse(bad['modeling_ready'])
        self.assertFalse(bad['native_geometry_save_reopen_acceptance'])

    def test_stale_registration_and_no_com_never_become_ready(self):
        result=assess([{'progid':'AutoCAD.Application','server_exists':False,'server_path':'D:/missing/acad.exe'}],
                      [{'path':'F:/CAD/acad.exe','status':'HashMismatch'}],[],{})
        self.assertFalse(result['modeling_ready'])
        self.assertEqual({r['code'] for r in result['problems']},
                         {'CAD_REGISTERED_SERVER_MISSING','CAD_GUI_BINARY_NOT_VERIFIED','CAD_COM_DOCUMENT_UNAVAILABLE'})

    def test_wrong_process_or_document_identity_never_passes(self):
        b={'ok':True,'result':{'protocol':'archjia.bridge/1','process_id':321,'document_key':'a'*64}}
        d={'ok':True,'result':{'process_id':322,'document_key':'b'*64}}
        self.assertFalse(assess([],[],[],{'bridge_status':b,'document_read':d})['modeling_ready'])

    def test_readable_read_only_document_is_not_modeling_ready(self):
        identity={'process_id':321,'document_key':'a'*64,'mutation_ready':False,'mutation_blockers':['DOCUMENT_READ_ONLY']}
        probe={'bridge_status':{'ok':True,'result':dict(identity,protocol='archjia.bridge/1')},'document_read':{'ok':True,'result':identity}}
        result=assess([], [{'path':'F:/CAD/acad.exe','status':'Valid'}],[{'process_id':321,'path':'F:/CAD/acad.exe'}],probe)
        self.assertTrue(result['com_document_ready']);self.assertFalse(result['modeling_ready'])

    def test_probe_is_read_only_and_does_not_retry_failed_attachment(self):
        class Client:
            def __init__(self):self.calls=[]
            def call(self,method,params):
                self.calls.append(method)
                raise NativeError('HOST_UNAVAILABLE','not connected')
        client=Client();probe=com_document(client)
        self.assertEqual(client.calls,['bridge_status'])
        self.assertFalse(probe['document_read']['checked'])


if __name__=='__main__':unittest.main()
