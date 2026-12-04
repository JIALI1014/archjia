import json,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import connect_hosts as c
import install_bridge


class RhinoLaunchTests(unittest.TestCase):
    def test_native_command_preserves_macro_without_c_runtime_escaped_quotes(self):
        value=c.rhino_windows_command(['F:/Program Files/Rhino/Rhino.exe','/nosplash','/notemplate',
                                      '/runscript=_-RunPythonScript "F:/ArchJIA/start.py"'])
        self.assertEqual(value,'"F:/Program Files/Rhino/Rhino.exe" /nosplash /notemplate /runscript="_-RunPythonScript F:/ArchJIA/start.py"')
        self.assertNotIn('\\"',value)

    def test_unicode_space_path_is_one_vendor_parenthesized_file_argument(self):
        for prefix in ('_-RunPythonScript','_-ScriptEditor _Run'):
            value=c.rhino_windows_command(['F:/Rhino.exe','/nosplash','/notemplate',
                                          '/runscript='+prefix+' "F:/我的 项目/start.py"'])
            self.assertIn(prefix+' (F:/我的 项目/start.py)',value)
            self.assertEqual(value.count('"'),4)

    def test_macro_delimiter_and_injected_suffix_fail_before_process_creation(self):
        for tail in ['/runscript=_-RunPythonScript "F:/bad) _Delete/start.py"',
                     '/runscript=_-RunPythonScript "F:/start.py" _Delete',
                     '/runscript=_-RunPythonScript "F:/bad\nname.py"']:
            with self.assertRaisesRegex(ValueError,'RHINO_STARTUP'):
                c.rhino_windows_command(['F:/Rhino.exe','/nosplash','/notemplate',tail])

    def test_runtime_switch_is_local_to_the_new_process_command(self):
        value=c.rhino_windows_command(['F:/Rhino.exe','/nosplash','/notemplate','/netfx',
                                      '/runscript=_-RunPythonScript "F:/ArchJIA/start.py"'])
        self.assertIn('/notemplate /netfx /runscript=',value)
        with self.assertRaisesRegex(ValueError,'COMMAND_INVALID'):
            c.rhino_windows_command(['F:/Rhino.exe','/nosplash','/notemplate','/unreviewed',
                                      '/runscript=_-RunPythonScript "F:/ArchJIA/start.py"'])

    def test_engine_choice_is_explicit_and_never_automatic_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'config').mkdir();bridge=root/'bridges/rhino';bridge.mkdir(parents=True)
            for name in ('start.py','start_ironpython.py'):(bridge/name).write_text('# own fixture\n')
            exe=root/'Rhino.exe';exe.write_bytes(b'fixture, never executed')
            config=root/'config/archjia.json'
            with mock.patch.object(c,'executable_major',return_value=8):
                self.assertIn('ScriptEditor _Run',c.launch_command('rhino',exe,root)[-1])
                config.write_text(json.dumps({'rhino_python_engine':'ironpython'}))
                self.assertIn('start_ironpython.py',c.launch_command('rhino',exe,root)[-1])
                config.write_text(json.dumps({'rhino_python_engine':'bad'}))
                with self.assertRaisesRegex(ValueError,'ENGINE_INVALID'):c.launch_command('rhino',exe,root)
            config.write_text(json.dumps({'rhino_python_engine':'cpython'}))
            with mock.patch.object(c,'executable_major',return_value=7):
                with self.assertRaisesRegex(ValueError,'ENGINE_UNSUPPORTED'):c.launch_command('rhino',exe,root)

    def test_profile_entry_matches_explicit_project_engine(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'config').mkdir();settings=root/'config/archjia.json'
            captured=[]
            def owned(host,version,destination,content,dry_run,extra):
                captured.append(content);return extra
            with mock.patch.object(install_bridge,'ROOT',root),mock.patch.object(install_bridge,'_install_owned',side_effect=owned),mock.patch.dict(install_bridge.os.environ,{'APPDATA':str(root/'profile')}):
                settings.write_text(json.dumps({'rhino_python_engine':'ironpython'}),encoding='utf-8')
                result=install_bridge.install_rhino('8.0',True)
                self.assertIn('_-RunPythonScript',result['start_command']);self.assertEqual(result['python_runtime'],'ironpython2')
                self.assertIn('start_ironpython.py',captured[-1]);self.assertFalse(captured[-1].startswith('#! python 3'))
                settings.write_text(json.dumps({'rhino_python_engine':'auto'}),encoding='utf-8')
                result=install_bridge.install_rhino('8.0',True)
                self.assertIn('_-ScriptEditor _Run ',result['start_command']);self.assertTrue(captured[-1].startswith('#! python 3'))
                settings.write_text(json.dumps({'rhino_python_engine':'cpython'}),encoding='utf-8')
                with self.assertRaises(ValueError):install_bridge.install_rhino('7.0',True)


if __name__=='__main__':unittest.main()
