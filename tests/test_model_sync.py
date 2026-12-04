"""Offline broker/receipt/state tests. Fake native execution never opens SU."""
import base64
import copy
import json
import math
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from extensions import model_sync as sync


def box(sid="room-a", x=0):
    return dict(source_id=sid, kind="box", name=sid, origin_mm=[x, 0, 0], size_mm=[3000, 4000, 2800])


def evidence_for(shape):
    w,d,h=[v/25.4 for v in shape['size_mm']]
    vertices=[[0,0,0],[w,0,0],[w,d,0],[0,d,0],[0,0,h],[w,0,h],[w,d,h],[0,d,h]]
    a=math.radians(shape.get('rotation_z_deg',0));c,s=math.cos(a),math.sin(a)
    x,y,z=[v/25.4 for v in shape['origin_mm']]
    edges=[(0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)]
    faces=[(0,3,2,1),(4,5,6,7),(0,1,5,4),(3,7,6,2),(0,4,7,3),(1,2,6,5)]
    return dict(name=shape['name'],transform=[c,s,0,0,-s,c,0,0,0,0,1,0,x,y,z,1],vertices=copy.deepcopy(vertices),
                edges=[dict(points=[vertices[i],vertices[j]],style=[False,False,False,'Untagged']) for i,j in edges],
                faces=[dict(outer=[vertices[i] for i in face],holes=[],front=None,back=None,style=['Untagged',False]) for face in faces],
                material=None,style=['Untagged',False])


class NativeFake:
    def __init__(self):
        self.binding = dict(process_id=77, document_object_id=88, document_path="C:/project/model.skp")
        self.groups = {}
        self.foreign = {999: {"name": "User geometry"}}
        self.counter = 10
        self.executions = 0
        self.writes = 0
        self.missing_receipt = False
        self.bad_nonce = False
        self.bad_shape = False
        self.before_apply = None
        self.deformed = set()
        self.last_receipt = None

    def rows(self):
        result = []
        for sid, value in sorted(self.groups.items()):
            evidence=value.get('evidence_override',evidence_for(value['shape']))
            result.append(dict(source_id=sid, persistent_id=value["pid"], fingerprint=sync.fingerprint_evidence(evidence),
                               fingerprint_version=sync.FINGERPRINT_VERSION,evidence=copy.deepcopy(evidence),
                               shape=copy.deepcopy(value["shape"]), unsupported=["unsupported_deformation"] if sid in self.deformed else []))
        return result

    def __call__(self, name, args):
        if name == "sketchup_bridge_status":
            return {"ok": True, "result": {"process_id": self.binding["process_id"]}}
        if name == "sketchup_get_scene_info":
            return {"ok": True, "result": {"path": self.binding["document_path"]}}
        if name != "sketchup_run_modeling_script":
            raise AssertionError(name)
        self.executions += 1
        content = Path(args["script_path"]).read_text(encoding="utf-8")
        self_test = re.search(r"spec = JSON.parse\(Base64.strict_decode64\('([^']+)'\)\)", content)
        spec = json.loads(base64.b64decode(self_test[1]))
        result = dict(ok=True, nonce=spec["nonce"], phase=spec["phase"], model_id=spec["model_id"], job_id=spec["job_id"], binding=copy.deepcopy(self.binding))
        if spec["binding"] and spec["binding"] != self.binding:
            result.update(ok=False, error="Bound document changed")
        elif spec["phase"] == "apply":
            if self.before_apply:
                self.before_apply(self)
            if sync._signature(self.rows()) != spec["expected_native"]:
                result.update(ok=False, error="Native state changed after preview")
            else:
                self.writes += 1
                for sid in spec["delete"]:
                    del self.groups[sid]
                for item in spec["elements"]:
                    sid = item["source_id"]
                    if sid not in spec["create"] + spec["update"]:
                        continue
                    pid = self.groups[sid]["pid"] if sid in self.groups else self.counter
                    self.counter += 1
                    self.groups[sid] = dict(pid=pid, shape=copy.deepcopy(item))
        result["groups"] = self.rows()
        if self.bad_nonce:
            result["nonce"] = "forged"
        if self.bad_shape and result["groups"]:
            result["groups"][0]["shape"]["size_mm"][0] += 10
        if not self.missing_receipt:
            Path(spec["receipt"]).write_text(json.dumps(result), encoding="utf-8")
        self.last_receipt = (Path(spec["receipt"]), copy.deepcopy(result))
        # This intentionally mimics the bridge's unconditional load-success reply.
        return {"ok": True, "result": {"script_path": args["script_path"]}}


class ModelSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.native = NativeFake()
        self.context = dict(root=self.root, call_upstream=self.native)
        self.source = self.root / "source.json"
        self.write_source([box()])

    def write_source(self, elements):
        self.source.write_text(json.dumps(dict(schema_version=sync.SCHEMA, model_id="test", units="mm", elements=elements)), encoding="utf-8")

    def preview(self):
        return sync.call("archjia_model_sync_preview", {"source_path": str(self.source)}, self.context)

    def apply(self, preview, job="job-1", **grants):
        return sync.call("archjia_model_sync_apply", dict(preview_id=preview["preview_id"], job_id=job, confirmed=True, **grants), self.context)

    def create(self):
        preview = self.preview()
        result = self.apply(preview, allow_create=True)
        self.assertTrue(result["ok"], result)
        return result

    def test_preview_does_not_mutate_geometry(self):
        result = self.preview()
        self.assertEqual(result["diff"]["create"], ["room-a"])
        self.assertEqual(self.native.writes, 0)
        self.assertFalse((self.root / "state/model-sync/test.json").exists())

    def test_separate_create_grant(self):
        result = self.apply(self.preview(), allow_update=True, allow_delete=True)
        self.assertEqual(result["code"], "AUTHORIZATION_REQUIRED")
        self.assertEqual(self.native.writes, 0)

    def test_create_identity_manifest_and_foreign_preservation(self):
        foreign = copy.deepcopy(self.native.foreign)
        result = self.create()
        self.assertEqual(result["mapping"]["room-a"]["persistent_id"], 10)
        manifest = json.loads((self.root / "state/model-sync/test.json").read_text())
        self.assertEqual(manifest["binding"], self.native.binding)
        self.assertEqual(self.native.foreign, foreign)

    def test_successful_job_is_idempotent(self):
        preview = self.preview()
        self.apply(preview, allow_create=True)
        calls = self.native.executions
        result = self.apply(preview, allow_create=True)
        self.assertTrue(result["idempotent_replay"])
        self.assertEqual(self.native.executions, calls)
        self.assertEqual(self.native.writes, 1)

    def test_update_preserves_persistent_id_and_requires_update_grant(self):
        self.create(); self.write_source([box(x=1000)])
        preview = self.preview()
        self.assertEqual(preview["diff"]["update"], ["room-a"])
        self.assertEqual(self.apply(preview, "update-1", allow_create=True)["code"], "AUTHORIZATION_REQUIRED")
        result = self.apply(preview, "update-2", allow_update=True)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mapping"]["room-a"]["persistent_id"], 10)

    def test_delete_requires_own_explicit_grant(self):
        self.create(); self.write_source([])
        preview = self.preview()
        self.assertEqual(self.apply(preview, "delete-1", allow_update=True)["code"], "AUTHORIZATION_REQUIRED")
        self.assertTrue(self.apply(preview, "delete-2", allow_delete=True)["ok"])
        self.assertEqual(self.native.groups, {})
        self.assertIn(999, self.native.foreign)

    def test_manual_native_change_conflicts(self):
        self.create()
        self.native.groups["room-a"]["shape"]["origin_mm"][0] += 100
        result = self.preview()
        self.assertEqual(result["diff"]["conflicts"][0]["reason"], "native_manual_change")
        self.assertEqual(self.apply(result, "conflict", allow_update=True)["code"], "CONFLICT")

    def test_native_changed_between_preview_apply_refuses(self):
        self.create(); self.write_source([box(x=100)])
        preview = self.preview()
        self.native.before_apply = lambda f: f.groups["room-a"]["shape"]["size_mm"].__setitem__(0, 5000)
        result = self.apply(preview, "raced", allow_update=True)
        self.assertEqual(result["code"], "NATIVE_REFUSED")
        self.assertEqual(self.native.writes, 1)

    def test_changed_source_refuses_stale_preview(self):
        preview = self.preview(); self.write_source([box(x=5)])
        self.assertEqual(self.apply(preview, allow_create=True)["code"], "SOURCE_CHANGED")

    def test_unknown_load_success_has_no_manifest_and_never_replays(self):
        preview = self.preview(); self.native.missing_receipt = True
        result = self.apply(preview, allow_create=True)
        self.assertEqual(result["code"], "NATIVE_OUTCOME_UNKNOWN")
        calls = self.native.executions
        self.assertEqual(self.apply(preview, allow_create=True)["code"], "JOB_OUTCOME_UNKNOWN")
        self.assertEqual(self.native.executions, calls)
        self.assertFalse((self.root / "state/model-sync/test.json").exists())

    def test_wrong_nonce_and_false_post_shape_never_commit_manifest(self):
        preview = self.preview(); self.native.bad_nonce = True
        self.assertEqual(self.apply(preview, allow_create=True)["code"], "INVALID_RECEIPT")
        self.assertFalse((self.root / "state/model-sync/test.json").exists())

    def test_late_native_receipt_recovers_without_reexecuting_write(self):
        preview = self.preview(); self.native.missing_receipt = True
        self.assertEqual(self.apply(preview, allow_create=True)["code"], "NATIVE_OUTCOME_UNKNOWN")
        path, data = self.native.last_receipt
        path.write_text(json.dumps(data), encoding="utf-8")
        self.native.missing_receipt = False
        result = self.apply(preview, allow_create=True)
        self.assertTrue(result["recovered_without_reexecution"], result)
        self.assertEqual(self.native.writes, 1)

    def test_late_receipt_cannot_adopt_a_subsequent_manual_change(self):
        preview = self.preview(); self.native.missing_receipt = True
        self.apply(preview, allow_create=True)
        path, data = self.native.last_receipt
        path.write_text(json.dumps(data), encoding="utf-8")
        self.native.missing_receipt = False
        self.native.groups["room-a"]["shape"]["origin_mm"][0] += 100
        self.assertEqual(self.apply(preview, allow_create=True)["code"], "RECOVERY_CONFLICT")

    def test_bad_post_shape_detected(self):
        preview = self.preview(); self.native.bad_shape = True
        self.assertEqual(self.apply(preview, allow_create=True)["code"], "INVALID_POST_STATE")

    def test_document_binding_refuses_a_different_document(self):
        self.create(); self.native.binding["document_object_id"] += 1
        self.assertEqual(self.preview()["code"], "NATIVE_REFUSED")

    def test_pull_reads_native_transform_and_explicit_adopt(self):
        self.create()
        self.native.groups["room-a"]["shape"].update(origin_mm=[1000, 2000, 0], size_mm=[6000, 4000, 2800], rotation_z_deg=90)
        target = self.root / "pulled.json"
        result = sync.call("archjia_model_sync_pull", dict(model_id="test", output_path=str(target)), self.context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(json.loads(target.read_text())["elements"][0]["rotation_z_deg"], 90)
        self.assertTrue(self.preview()["diff"]["conflicts"])
        result = sync.call("archjia_model_sync_pull", dict(model_id="test", output_path=str(self.root / "adopt.json"), adopt=True, confirmed=True), self.context)
        self.assertTrue(result["native_edits_adopted"])
        self.assertFalse(self.preview()["diff"]["conflicts"])

    def test_pull_unsupported_deformation_is_flagged_not_exported(self):
        self.create(); self.native.deformed.add("room-a")
        target = self.root / "pulled.json"
        result = sync.call("archjia_model_sync_pull", dict(model_id="test", output_path=str(target), adopt=True, confirmed=True), self.context)
        self.assertEqual(result["status"], "UNSUPPORTED")
        self.assertFalse(target.exists())

    def test_unchanged_apply_does_not_open_native_write_operation(self):
        self.create()
        result = self.apply(self.preview(), "noop")
        self.assertEqual(result["status"], "UNCHANGED")
        self.assertEqual(self.native.writes, 1)

    def test_source_validation_rejects_nan_duplicate_and_unsupported(self):
        for elements in ([box(), box()], [dict(box(), kind="mesh")], [dict(box(), size_mm=[1, float("nan"), 3])]):
            self.write_source(elements)
            self.assertFalse(self.preview()["ok"])
        self.assertEqual(self.native.executions, 0)

    def rebind(self, **overrides):
        params=dict(model_id='test',expected_process_id=self.native.binding['process_id'],expected_document_path=self.native.binding['document_path'],confirmed=True)
        params.update(overrides)
        return sync.call('archjia_model_sync_rebind',params,self.context)

    def test_rebind_same_saved_file_new_pid_requires_exact_native_identity(self):
        self.create();self.native.binding.update(process_id=177,document_object_id=188)
        result=self.rebind()
        self.assertEqual(result['status'],'REBOUND',result)
        self.assertFalse(result['native_mutated'])
        manifest=json.loads((self.root/'state/model-sync/test.json').read_text())
        self.assertEqual(manifest['binding_history'][0]['previous_binding']['process_id'],77)
        self.assertEqual(manifest['binding']['process_id'],177)
        self.assertFalse(self.preview()['diff']['conflicts'])
        self.assertEqual(self.native.writes,1)

    def test_rebind_rejects_changed_geometry_without_adoption(self):
        self.create();before=(self.root/'state/model-sync/test.json').read_bytes()
        self.native.binding.update(process_id=177,document_object_id=188)
        self.native.groups['room-a']['shape']['origin_mm'][0]+=1
        self.assertEqual(self.rebind()['code'],'REBIND_CONFLICT')
        self.assertEqual((self.root/'state/model-sync/test.json').read_bytes(),before)

    def test_rebind_changed_path_has_separate_grant(self):
        self.create();self.native.binding.update(document_object_id=99,document_path='C:/project/saved-copy.skp')
        self.assertEqual(self.rebind()['code'],'PATH_CHANGE_REQUIRED')
        self.assertTrue(self.rebind(allow_path_change=True)['ok'])

    def test_rebind_pid_mismatch_and_unsaved_path_refused(self):
        self.create();calls=self.native.executions
        self.assertEqual(self.rebind(expected_process_id=999)['code'],'EXPECTED_PID_MISMATCH')
        self.assertEqual(self.native.executions,calls)
        self.assertEqual(self.rebind(expected_document_path='')['code'],'SAVED_DOCUMENT_REQUIRED')

    def test_rebind_rejects_missing_owned_id_or_replaced_persistent_id(self):
        self.create();self.native.binding.update(process_id=177,document_object_id=188)
        self.native.groups['room-a']['pid']+=100
        self.assertEqual(self.rebind()['code'],'REBIND_CONFLICT')
        del self.native.groups['room-a']
        self.assertEqual(self.rebind()['code'],'REBIND_CONFLICT')

    def test_fingerprint_ignores_enumeration_and_cyclic_loop_start(self):
        evidence=evidence_for(sync.validate_source(dict(schema_version=sync.SCHEMA,model_id='a',units='mm',elements=[box()]))['elements'][0])
        changed=copy.deepcopy(evidence)
        changed['vertices'].reverse();changed['edges'].reverse();changed['faces'].reverse()
        for edge in changed['edges']:edge['points'].reverse()
        for face in changed['faces']:face['outer']=face['outer'][2:]+face['outer'][:2]
        self.assertEqual(sync.fingerprint_evidence(evidence),sync.fingerprint_evidence(changed))

    def test_fingerprint_binds_edge_style_to_geometry(self):
        evidence=evidence_for(dict(box(),rotation_z_deg=0))
        evidence['edges'][0]['style'][0]=True
        reordered=copy.deepcopy(evidence);reordered['edges'].reverse()
        self.assertEqual(sync.fingerprint_evidence(evidence),sync.fingerprint_evidence(reordered))
        moved_style=copy.deepcopy(evidence)
        moved_style['edges'][0]['style'],moved_style['edges'][1]['style']=moved_style['edges'][1]['style'],moved_style['edges'][0]['style']
        self.assertNotEqual(sync.fingerprint_evidence(evidence),sync.fingerprint_evidence(moved_style))

    def test_fingerprint_tolerance_but_real_geometry_style_winding_change(self):
        evidence=evidence_for(dict(box(),size_mm=[25.4,50.8,76.2],rotation_z_deg=0))
        noise=copy.deepcopy(evidence);noise['vertices'][0][0]+=1e-8;noise['transform'][12]+=1e-11
        self.assertEqual(sync.fingerprint_evidence(evidence),sync.fingerprint_evidence(noise))
        for mutation in ('geometry','style','winding'):
            changed=copy.deepcopy(evidence)
            if mutation=='geometry':changed['vertices'][0][0]+=.001
            elif mutation=='style':changed['faces'][0]['front']=['paint',[255,0,0,255],.5]
            else:changed['faces'][0]['outer'].reverse()
            self.assertNotEqual(sync.fingerprint_evidence(evidence),sync.fingerprint_evidence(changed),mutation)

    def test_reordered_native_evidence_does_not_create_manual_conflict(self):
        self.create();row=self.native.groups['room-a'];evidence=evidence_for(row['shape'])
        evidence['faces'].reverse();evidence['edges'].reverse()
        for face in evidence['faces']:face['outer']=face['outer'][1:]+face['outer'][:1]
        row['evidence_override']=evidence
        self.assertFalse(self.preview()['diff']['conflicts'])

    def test_legacy_baseline_requires_explicit_upgrade_and_readonly_pull_preserves_it(self):
        self.create();path=self.root/'state/model-sync/test.json';manifest=json.loads(path.read_text())
        manifest.pop('fingerprint_version');path.write_text(json.dumps(manifest))
        before=path.read_bytes()
        self.assertEqual(self.preview()['code'],'BASELINE_UPGRADE_REQUIRED')
        self.assertEqual(self.rebind()['code'],'BASELINE_UPGRADE_REQUIRED')
        result=sync.call('archjia_model_sync_pull',dict(model_id='test',output_path=str(self.root/'legacy-review.json')),self.context)
        self.assertTrue(result['baseline_upgrade_required'],result)
        self.assertEqual(path.read_bytes(),before)
        result=sync.call('archjia_model_sync_pull',dict(model_id='test',output_path=str(self.root/'legacy-adopt.json'),adopt=True,confirmed=True),self.context)
        self.assertTrue(result['baseline_upgraded'],result)
        self.assertEqual(json.loads(path.read_text())['fingerprint_version'],sync.FINGERPRINT_VERSION)
        self.assertFalse(self.preview()['diff']['conflicts'])

    def test_legacy_review_after_restart_and_path_change_needs_explicit_adoption(self):
        self.create();path=self.root/'state/model-sync/test.json';manifest=json.loads(path.read_text());manifest.pop('fingerprint_version');path.write_text(json.dumps(manifest))
        before=path.read_bytes();self.native.binding.update(process_id=177,document_object_id=188,document_path='C:/project/new-name.skp')
        args=dict(model_id='test',output_path=str(self.root/'review-after-restart.json'))
        result=sync.call('archjia_model_sync_pull',args,self.context)
        self.assertTrue(result['ok'],result);self.assertTrue(result['baseline_upgrade_required']);self.assertFalse(result['native_changes_comparable'])
        self.assertEqual(path.read_bytes(),before)
        args.update(output_path=str(self.root/'upgrade-after-restart.json'),adopt=True,confirmed=True)
        self.assertEqual(sync.call('archjia_model_sync_pull',args,self.context)['code'],'PATH_CHANGE_REQUIRED')
        args['allow_path_change']=True
        result=sync.call('archjia_model_sync_pull',args,self.context)
        self.assertTrue(result['baseline_upgraded'],result)
        self.assertEqual(json.loads(path.read_text())['binding'],self.native.binding)
        self.assertEqual(self.native.writes,1)


if __name__ == "__main__":
    unittest.main()
