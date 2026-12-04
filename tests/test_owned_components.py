"""File-backed installation, preference restoration and scoped purge transactions."""
import hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import lifecycle,maintenance,owned_components as owned,install_bridge,build_sketchup_rbz

class OwnedComponentsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-owned-');self.base=Path(self.temp.name)
        self.root=self.base/'ArchJIA';self.root.mkdir();(self.root/'core').mkdir();(self.root/'core/current.py').write_text('answer=1\n')
        self.profile=self.base/'profiles';self.profile.mkdir();self.loader=self.profile/'archjia_bridge.rb'
    def tearDown(self):self.temp.cleanup()
    def install(self,component='sketchup-2025',data=b'v1',paths=None):
        paths=paths or [str(self.loader)]
        capture=owned.capture(self.root,component,paths,[str(self.profile)])
        self.loader.write_bytes(data)
        owned.record_after(self.root,capture['checkpoint_id'])
        return capture

    def test_absent_baseline_is_removed_and_other_plugins_preserved(self):
        foreign=self.profile/'foreign.rb';foreign.write_bytes(b'unchanged')
        self.install();review=owned.restore(self.root,'sketchup-2025')
        self.assertTrue(review['dry_run']);self.assertEqual(self.loader.read_bytes(),b'v1')
        result=owned.restore(self.root,'sketchup-2025',confirmed=True)
        self.assertFalse(self.loader.exists());self.assertEqual(foreign.read_bytes(),b'unchanged')
        self.assertEqual(json.loads(Path(result['recovery_receipt']).read_text())['state'],'completed')

    def test_overlapping_components_cannot_claim_the_same_external_file(self):
        self.install()
        with self.assertRaisesRegex(ValueError,'another component'):owned.capture(self.root,'second-owner',[str(self.loader)],[str(self.profile)])
        self.assertEqual(self.loader.read_bytes(),b'v1');self.assertNotIn('second-owner',owned._registry(self.root)['components'])

    def test_upgrade_baseline_survives_snapshot_and_component_rollback(self):
        self.loader.write_bytes(b'original');first=self.install()
        snap=lifecycle.snapshot(self.root)
        self.install(data=b'v2');self.assertEqual(self.loader.read_bytes(),b'v2')
        result=lifecycle.rollback(snap['snapshot_id'],self.root,restore_components=True)
        self.assertTrue(result['component_restore_requested']);self.assertEqual(self.loader.read_bytes(),b'v1')
        owned.restore(self.root,'sketchup-2025',confirmed=True);self.assertEqual(self.loader.read_bytes(),b'original')
        self.assertEqual(owned._registry(self.root)['components']['sketchup-2025']['baseline'],first['checkpoint_id'])

    def test_binary_blender_preferences_exact_restore_with_loader(self):
        preferences=self.profile/'config/userpref.blend';preferences.parent.mkdir();preferences.write_bytes(b'BLENDER-original\x00\x01')
        paths=[{'path':str(self.loader),'kind':'loader'},{'path':str(preferences),'kind':'preferences'}]
        checkpoint=owned.capture(self.root,'blender-5.0',paths,[str(self.profile)])
        self.loader.write_bytes(b'new-addon');preferences.write_bytes(b'BLENDER-enabled\x00\x02')
        owned.record_after(self.root,checkpoint['checkpoint_id'])
        owned.restore(self.root,'blender-5.0',confirmed=True)
        self.assertEqual(preferences.read_bytes(),b'BLENDER-original\x00\x01');self.assertFalse(self.loader.exists())

    def test_changed_preference_blocks_all_component_writes(self):
        pref=self.profile/'userpref.blend';pref.write_bytes(b'original')
        c=owned.capture(self.root,'blender-prefs',[{'path':str(pref),'kind':'preferences'}],[str(self.profile)])
        pref.write_bytes(b'enabled');owned.record_after(self.root,c['checkpoint_id']);self.install()
        pref.write_bytes(b'user-edited')
        with self.assertRaisesRegex(ValueError,'changed'):owned.restore_all_baselines(self.root,True)
        self.assertEqual(pref.read_bytes(),b'user-edited');self.assertEqual(self.loader.read_bytes(),b'v1')

    def test_partial_restore_io_failure_recovers_already_changed_files(self):
        pref=self.profile/'userpref.blend';pref.write_bytes(b'old-pref');self.loader.write_bytes(b'old-loader')
        checkpoint=owned.capture(self.root,'two-files',[str(self.loader),{'path':str(pref),'kind':'preferences'}],[str(self.profile)])
        self.loader.write_bytes(b'new-loader');pref.write_bytes(b'new-pref');owned.record_after(self.root,checkpoint['checkpoint_id'])
        original=owned.os.replace;raised=False
        def replace(source,destination):
            nonlocal raised
            if Path(destination)==pref and not raised:raised=True;raise OSError('simulated preference write failure')
            return original(source,destination)
        with mock.patch.object(owned.os,'replace',side_effect=replace):
            with self.assertRaisesRegex(OSError,'preference write failure'):owned.restore(self.root,'two-files',confirmed=True)
        self.assertEqual(self.loader.read_bytes(),b'new-loader');self.assertEqual(pref.read_bytes(),b'new-pref')
        receipt=json.loads(next((self.root/'state/owned-components/recovery').glob('*/receipt.json')).read_text())
        self.assertEqual(receipt['state'],'rolled_back');self.assertEqual(receipt['recovered_files'],[str(self.loader)])

    def test_edited_loader_blocks_upgrade_and_corrupt_backup_blocks_restore(self):
        self.loader.write_bytes(b'original');checkpoint=self.install();self.loader.write_bytes(b'manual')
        with self.assertRaisesRegex(ValueError,'changed'):owned.capture(self.root,'sketchup-2025',[str(self.loader)],[str(self.profile)])
        self.loader.write_bytes(b'v1');record=owned._checkpoint(self.root,checkpoint['checkpoint_id'])
        (self.root/record['entries'][0]['before']['backup']).write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError,'SHA-256'):owned.restore(self.root,'sketchup-2025',confirmed=True)
        self.assertEqual(self.loader.read_bytes(),b'v1')

    def test_component_paths_are_bounded_and_models_excluded(self):
        for path,kind in [(self.base/'outside.rb','loader'),(self.profile/'design.blend','preferences'),(self.profile/'model.skp','loader')]:
            with self.assertRaises(ValueError):owned.capture(self.root,'bad',[{'path':str(path),'kind':kind}],[str(self.profile)])
        with self.assertRaises(ValueError):owned.capture(self.root,'bad',[str(self.loader)],[self.loader.anchor])
        with mock.patch.object(owned,'LIMIT',2):
            self.loader.write_bytes(b'long')
            with self.assertRaisesRegex(ValueError,'64 MiB'):owned.capture(self.root,'large',[str(self.loader)],[str(self.profile)])

    def test_record_after_digest_and_pending_transaction_guard(self):
        checkpoint=owned.capture(self.root,'pending',[str(self.loader)],[str(self.profile)]);self.loader.write_bytes(b'actual')
        with self.assertRaisesRegex(ValueError,'expected digest'):owned.record_after(self.root,checkpoint['checkpoint_id'],{str(self.loader):'0'*64})
        with self.assertRaisesRegex(ValueError,'prior component change'):owned.capture(self.root,'pending',[str(self.loader)],[str(self.profile)])
        owned.record_after(self.root,checkpoint['checkpoint_id'],{str(self.loader):hashlib.sha256(b'actual').hexdigest()})

    def test_pending_transaction_remains_inspectable_and_blocks_healthy_snapshot(self):
        owned.capture(self.root,'pending',[str(self.loader)],[str(self.profile)])
        self.assertEqual(owned.status(self.root)['pending_count'],1)
        with self.assertRaisesRegex(ValueError,'pending'):lifecycle.snapshot(self.root)

    def test_uninstall_restores_registered_loader_and_preferences_without_purge(self):
        appdata=self.base/'AppData';profile=appdata/'SketchUp/SketchUp 2025/SketchUp/Plugins';profile.mkdir(parents=True)
        loader=profile/'archjia_bridge.rb';foreign=profile/'other.rb';foreign.write_bytes(b'third-party')
        pref=appdata/'Blender Foundation/Blender/5.0/config/userpref.blend';pref.parent.mkdir(parents=True);pref.write_bytes(b'old preferences')
        c=owned.capture(self.root,'su-test',[str(loader)],[str(profile)])
        content=b'# ArchJIA owned SketchUp entry point.\nnew code\n';loader.write_bytes(content);owned.record_after(self.root,c['checkpoint_id'])
        first=c['checkpoint_id'];c=owned.capture(self.root,'su-test',[str(loader)],[str(profile)])
        latest=b'# ArchJIA owned SketchUp entry point.\nlatest code\n';loader.write_bytes(latest);owned.record_after(self.root,c['checkpoint_id'])
        owned.restore(self.root,'su-test',first,True,'after')  # Deployment receipt may still name the newer version.
        c=owned.capture(self.root,'blender-preferences',[{'path':str(pref),'kind':'preferences'}],[str(pref.parent)])
        pref.write_bytes(b'enabled');owned.record_after(self.root,c['checkpoint_id'])
        receipt=self.root/'state/native/deployment.json';receipt.parent.mkdir(parents=True);receipt.write_text(json.dumps({'loader':str(loader),'loader_sha256':hashlib.sha256(latest).hexdigest()}))
        model=self.root/'jobs/keep.skp';model.parent.mkdir();model.write_bytes(b'keep')
        with mock.patch.dict(os.environ,{'APPDATA':str(appdata)}):
            review=maintenance.uninstall_loader(self.root)
            self.assertTrue(review['dry_run']);self.assertTrue(loader.is_file());self.assertEqual(pref.read_bytes(),b'enabled')
            result=maintenance.uninstall_loader(self.root,True)
        self.assertFalse(loader.exists());self.assertEqual(pref.read_bytes(),b'old preferences');self.assertEqual(foreign.read_bytes(),b'third-party');self.assertEqual(model.read_bytes(),b'keep')
        self.assertTrue(result['restored_components']['ok']);self.assertTrue(json.loads((self.root/'.mcp.json').read_text())['mcpServers']['archjia']['disabled'])

    def test_purge_requires_exact_plan_and_preserves_active_source_models_runtime(self):
        cache=self.root/'state/cache';cache.mkdir(parents=True);(cache/'result.json').write_bytes(b'cached')
        model=self.root/'jobs/source.skp';model.parent.mkdir();model.write_bytes(b'model')
        runtime=self.root/'runtime/lib.py';runtime.parent.mkdir();runtime.write_bytes(b'third-party')
        lifecycle.snapshot(self.root);review=maintenance.plan_purge(self.root,['cache','snapshots'])
        self.assertTrue((cache/'result.json').exists())
        for confirmed,digest in [(False,review['plan_sha256']),(True,'0'*64)]:
            with self.assertRaises(ValueError):maintenance.purge(self.root,review['plan_path'],digest,confirmed)
        applied=maintenance.purge(self.root,review['plan_path'],review['plan_sha256'],True)
        self.assertTrue(Path(applied['receipt_path']).is_file());self.assertFalse(cache.exists())
        self.assertEqual(model.read_bytes(),b'model');self.assertEqual(runtime.read_bytes(),b'third-party');self.assertEqual((self.root/'core/current.py').read_text(),'answer=1\n')
        self.assertTrue(Path(review['plan_path']).is_file())
        with self.assertRaisesRegex(ValueError,'already submitted'):maintenance.purge(self.root,review['plan_path'],review['plan_sha256'],True)

    def test_purge_changed_inventory_and_forged_target_are_refused(self):
        cache=self.root/'state/cache';cache.mkdir(parents=True);file=cache/'result.json';file.write_bytes(b'first')
        review=maintenance.plan_purge(self.root,['cache']);file.write_bytes(b'edited')
        with self.assertRaisesRegex(ValueError,'targets changed'):maintenance.purge(self.root,review['plan_path'],review['plan_sha256'],True)
        plan=Path(review['plan_path']);data=json.loads(plan.read_text());data['files'][0]['path']='core/current.py';plan.write_text(json.dumps(data))
        with self.assertRaises(ValueError):maintenance.purge(self.root,plan,hashlib.sha256(plan.read_bytes()).hexdigest(),True)
        self.assertEqual(file.read_bytes(),b'edited');self.assertTrue((self.root/'core/current.py').is_file())

    def test_purge_rejects_models_executable_cache_and_unknown_scopes(self):
        with self.assertRaises(ValueError):maintenance.plan_purge(self.root,['runtime'])
        with self.assertRaises(ValueError):maintenance.plan_purge(self.root,[])
        cache=self.root/'state/cache';cache.mkdir(parents=True)
        for name in ('model.skp','code.py'):
            file=cache/name;file.write_bytes(b'preserve')
            with self.assertRaises(ValueError):maintenance.plan_purge(self.root,['cache'])
            self.assertEqual(file.read_bytes(),b'preserve');file.unlink()

    @unittest.skipUnless(os.name=='nt','Windows reparse-point contract')
    def test_junction_in_cache_does_not_reach_outside(self):
        cache=self.root/'state/cache';cache.mkdir(parents=True);outside=self.base/'outside';outside.mkdir();file=outside/'important.json';file.write_bytes(b'preserve')
        link=cache/'foreign';quote=lambda p:"'"+str(p).replace("'","''")+"'"
        process=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path '+quote(link)+' -Target '+quote(outside)+' | Out-Null'],capture_output=True)
        if process.returncode:self.skipTest('Junction creation unavailable')
        try:
            with self.assertRaises(lifecycle.LifecycleError):maintenance.plan_purge(self.root,['cache'])
            with self.assertRaises(ValueError):owned.capture(self.root,'linked',[str(link/'important.json')],[str(cache)])
            self.assertEqual(file.read_bytes(),b'preserve')
        finally:link.rmdir()

    @unittest.skipUnless(os.name=='nt','Windows migrated-profile contract')
    def test_known_migrated_profile_resolves_once_and_nested_escape_is_refused(self):
        appdata=self.base/'AppData';appdata.mkdir();physical=self.base/'migrated/SketchUp';physical.mkdir(parents=True)
        plugins=physical/'SketchUp 2025/SketchUp/Plugins';plugins.mkdir(parents=True);target=plugins/'archjia_bridge.rb';target.write_bytes(b'owned')
        alias=appdata/'SketchUp';quote=lambda p:"'"+str(p).replace("'","''")+"'"
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path '+quote(alias)+' -Target '+quote(physical)+' | Out-Null'],capture_output=True)
        if result.returncode:self.skipTest('Junction creation unavailable')
        try:
            resolved=maintenance._profile_file(alias/'SketchUp 2025/SketchUp/Plugins/archjia_bridge.rb',alias)
            self.assertEqual(resolved,target.resolve())
            self.assertEqual(maintenance._profile_file(target.resolve(),alias),target.resolve())
            outside=self.base/'unrelated';outside.mkdir();other=outside/'archjia_bridge.rb';other.write_bytes(b'foreign')
            with self.assertRaises(ValueError):maintenance._profile_file(other,alias)
            nested=physical/'unexpected';subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path '+quote(nested)+' -Target '+quote(outside)+' | Out-Null'],check=True,capture_output=True)
            try:
                with self.assertRaises(ValueError):maintenance._profile_file(alias/'unexpected/archjia_bridge.rb',alias)
                with self.assertRaises(ValueError):maintenance._profile_file(nested/'archjia_bridge.rb',alias)
                self.assertEqual(other.read_bytes(),b'foreign')
            finally:nested.rmdir()
            internal_target=physical/'internal-target';internal_target.mkdir();inner=internal_target/'archjia_bridge.rb';inner.write_bytes(b'internal redirection preserved')
            nested=physical/'internal-alias';subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path '+quote(nested)+' -Target '+quote(internal_target)+' | Out-Null'],check=True,capture_output=True)
            try:
                for spelling in (alias/'internal-alias/archjia_bridge.rb',nested/'archjia_bridge.rb'):
                    with self.assertRaises(ValueError):maintenance._profile_file(spelling,alias)
                self.assertEqual(inner.read_bytes(),b'internal redirection preserved')
            finally:nested.rmdir()
        finally:alias.rmdir()

    @unittest.skipUnless(os.name=='nt','Windows migrated-profile install and uninstall contract')
    def test_profile_alias_install_upgrade_and_uninstall_include_startup_component(self):
        appdata=self.base/'AppData';appdata.mkdir();physical=self.base/'physical/SketchUp';physical.mkdir(parents=True)
        plugins=physical/'SketchUp 2025/SketchUp/Plugins';plugins.mkdir(parents=True)
        alias=appdata/'SketchUp';quote=lambda p:"'"+str(p).replace("'","''")+"'"
        process=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path '+quote(alias)+' -Target '+quote(physical)+' | Out-Null'],capture_output=True)
        if process.returncode:self.skipTest('Junction creation unavailable')
        members=build_sketchup_rbz.package_members(ROOT);next_members=dict(members)
        next_members['archjia_startup.rb']+=b'\n# Owned startup upgrade fixture.\n'
        manifest=json.loads(next_members['archjia_bridge/package.json'])
        manifest['files']['archjia_startup.rb']=hashlib.sha256(next_members['archjia_startup.rb']).hexdigest()
        next_members['archjia_bridge/package.json']=(json.dumps(manifest,sort_keys=True,indent=2)+'\n').encode()
        native=self.root/'state/native';native.mkdir(parents=True)
        token=native/'bridge-token';token.write_text('ab'*32,encoding='ascii')
        config=self.root/'config/archjia.json';config.parent.mkdir();config.write_text('{"product":"ArchJIA"}',encoding='utf-8')
        (native/'bridge.json').write_text(json.dumps({'protocol':'archjia.bridge/1','token_file':str(token),'script_roots':[str(self.root)],'endpoints':{'sketchup':{'host':'127.0.0.1','port':19877}}}),encoding='utf-8')
        (self.root/'.mcp.json').write_text('{"mcpServers":{"archjia":{"command":"owned"}}}',encoding='utf-8')
        foreign=plugins/'other.rb';foreign.write_bytes(b'foreign plugin')
        model=self.root/'jobs/keep.skp';model.parent.mkdir();model.write_bytes(b'user model preserved')
        pointer=self.base/'machine/sketchup-pairing.json'
        try:
            with mock.patch.dict(os.environ,{'APPDATA':str(appdata),'ARCHJIA_SKETCHUP_PAIRING_FILE':str(pointer)}),mock.patch.object(install_bridge,'ROOT',self.root):
                with mock.patch.object(build_sketchup_rbz,'package_members',return_value=members):first=install_bridge.install_sketchup('2025')
                self.assertIn('startup_checkpoint_id',first)
                with mock.patch.object(build_sketchup_rbz,'package_members',return_value=next_members):upgrade=install_bridge.install_sketchup('2025')
                self.assertNotEqual(first['startup_checkpoint_id'],upgrade['startup_checkpoint_id'])
                self.assertEqual((plugins/'archjia_startup.rb').read_bytes(),next_members['archjia_startup.rb'])
                before={p.name:p.read_bytes() for p in plugins.iterdir() if p.is_file()}
                review=maintenance.uninstall_loader(self.root)
                self.assertEqual({p.name:p.read_bytes() for p in plugins.iterdir() if p.is_file()},before)
                startup=next(c for c in review['component_baselines'] if c['component']=='sketchup-2025-startup')
                self.assertEqual([Path(p['path']).name for p in startup['files']],['archjia_startup.rb'])
                result=maintenance.uninstall_loader(self.root,True)
                self.assertTrue(result['restored_components']['ok'])
            self.assertFalse((plugins/'archjia_startup.rb').exists())
            self.assertFalse((plugins/'archjia_bridge.rb').exists())
            self.assertTrue(all(not (plugins/p).exists() for p in members))
            self.assertEqual(foreign.read_bytes(),b'foreign plugin');self.assertEqual(model.read_bytes(),b'user model preserved')
            self.assertFalse(pointer.exists());self.assertEqual(token.read_text(),'ab'*32)
        finally:alias.rmdir()

if __name__=='__main__':unittest.main()
