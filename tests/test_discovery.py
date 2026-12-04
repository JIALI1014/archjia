"""Progressive discovery preserves schemas and live diagnostic/identity data."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import discovery


def tool(name, description, extra=None):
    return {"name":name,"description":description,"inputSchema":{"type":"object","properties":extra or {"confirmed":{"const":True}},"additionalProperties":False}}


CATALOG=[
    tool("archjia_sketchup_capture_view","Capture native viewport without changing geometry."),
    tool("archjia_rhino_capture_view","Capture the active Rhino viewport."),
    tool("archjia_sketchup_create_box","Create an editable top-level SketchUp box."),
    tool("archjia_model_sync_preview","Read native boxes and preview the semantic diff."),
    tool("archjia_layout_generate","Generate constrained room layouts offline."),
    tool("archjia_cad_get_document_info","Read actual CAD document identity."),
    tool("archjia_sketchup_get_scene_info","Read actual SketchUp scene metadata."),
]


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        discovery._CATALOG_CACHE.clear();discovery._REFERENCE_CACHE.clear()

    def test_chinese_capture_query_ranks_capture_before_host_only_match(self):
        result=discovery.discover(CATALOG,"SketchUp 截图",host="sketchup")
        self.assertEqual(result["results"][0]["name"],"archjia_sketchup_capture_view")
        self.assertNotIn("archjia_rhino_capture_view",{row["name"] for row in result["results"]})
        self.assertTrue(all(set(row)=={"name","description"} for row in result["results"]))

    def test_semantic_sync_is_targeted_to_sketchup(self):
        result=discovery.discover(CATALOG,"同步 预览",host="sketchup")
        self.assertEqual(result["results"][0]["name"],"archjia_model_sync_preview")
        other=discovery.discover(CATALOG,"同步",host="rhino")
        self.assertNotIn("archjia_model_sync_preview",{row["name"] for row in other["results"]})

    def test_unique_host_in_query_filters_without_an_extra_parameter(self):
        catalog=CATALOG+[tool("archjia_blender_capture_view","Capture a Blender viewport."),tool("archjia_capture_view","Capture a SketchUp viewport and restore the camera.")]
        for query in ("SketchUp 截图","SU截图","草图大师截图"):
            result=discovery.discover(catalog,query)
            names={row["name"] for row in result["results"]}
            self.assertTrue(result["host_inferred_from_query"])
            self.assertEqual(result["host"],"sketchup")
            self.assertIn("archjia_capture_view",names)
            self.assertIn("archjia_sketchup_capture_view",names)
            self.assertNotIn("archjia_blender_capture_view",names)
            self.assertNotIn("archjia_rhino_capture_view",names)
            self.assertNotIn("archjia_sketchup_create_box",names)

    def test_ambiguous_host_query_does_not_choose_a_host(self):
        result=discovery.discover(CATALOG,"Rhino和SketchUp截图")
        self.assertEqual(result["host"],"any");self.assertFalse(result["host_inferred_from_query"])
        names={row["name"] for row in result["results"]}
        self.assertIn("archjia_sketchup_capture_view",names);self.assertIn("archjia_rhino_capture_view",names)

    def test_no_match_does_not_suggest_unrelated_tools(self):
        self.assertEqual(discovery.discover(CATALOG,"imaginary_unimplemented_api")["results"],[])

    def test_pagination_is_stable_without_missing_tools(self):
        first=discovery.discover(CATALOG,"",limit=3)
        second=discovery.discover(CATALOG,"",limit=25,offset=first["next_offset"])
        names=[row["name"] for row in first["results"]+second["results"]]
        self.assertEqual(names,sorted(row["name"] for row in CATALOG))

    def test_static_cache_invalidates_schema_change_and_protects_source(self):
        catalog=copy.deepcopy(CATALOG)
        first=discovery.discover(catalog,"box")
        second=discovery.discover(catalog,"box")
        self.assertFalse(first["static_index_cache_hit"]);self.assertTrue(second["static_index_cache_hit"])
        catalog[2]["inputSchema"]["properties"]["confirmed"]={"const":False}
        changed=discovery.discover(catalog,"box")
        self.assertNotEqual(changed["catalog_sha256"],first["catalog_sha256"])
        exact=discovery.describe(catalog,[catalog[2]["name"]])
        exact["tools"][0]["inputSchema"]["properties"]["confirmed"]={"const":"invalid"}
        self.assertEqual(discovery.describe(catalog,[catalog[2]["name"]])["tools"][0]["inputSchema"],catalog[2]["inputSchema"])

    def test_describe_preserves_whole_schema_and_constraints(self):
        schema={"shape":{"type":"object","required":["id"],"properties":{"id":{"type":"integer","minimum":1}},"additionalProperties":False}}
        item=tool("archjia_semantic_example","Example.",schema)
        result=discovery.describe([item],[item["name"]])
        self.assertEqual(result["tools"],[item]);self.assertTrue(result["schemas_complete"])

    def test_schema_budget_fails_instead_of_cutting_json(self):
        item=tool("archjia_large_schema","Large.",{("field_"+str(i)):{"type":"string","description":"x"*100} for i in range(30)})
        result=discovery.describe([item],[item["name"]],max_chars=1024)
        self.assertFalse(result["ok"]);self.assertEqual(result["code"],"SCHEMA_BUDGET_EXCEEDED")
        self.assertNotIn("tools",result)
        full=discovery.describe([item],[item["name"]],max_chars=result["required_chars"])
        self.assertEqual(full["tools"],[item])

    def test_unknown_name_is_an_error_not_partial_success(self):
        result=discovery.describe(CATALOG,[CATALOG[0]["name"],"archjia_unknown"])
        self.assertEqual(result["code"],"UNKNOWN_TOOL");self.assertEqual(result["tools"],[])

    def test_invalid_budgets_hosts_and_duplicate_names(self):
        for kwargs in ({"host":"random"},{"limit":True},{"limit":26},{"offset":-1},{"context_budget_chars":10}):
            with self.assertRaises(discovery.DiscoveryError):discovery.discover(CATALOG,"capture",**kwargs)
        with self.assertRaises(discovery.DiscoveryError):discovery.describe(CATALOG,[CATALOG[0]["name"]]*2)

    def test_large_static_catalogue_reduction_is_measured_not_claimed(self):
        catalog=[tool("archjia_sketchup_example_"+str(i),"Create test box "+str(i),{"data":{"type":"string","description":"x"*1000}}) for i in range(99)]
        result=discovery.measure(catalog,"sketchup example",names=[catalog[0]["name"]])
        self.assertGreater(result["discovery_plus_selected_byte_reduction_percent"],90)
        self.assertIn("not an actual tokenizer",result["measurement"])
        self.assertFalse(result["live_results_compressed"])

    def test_three_tool_contracts_are_read_only(self):
        tools=discovery.tools();self.assertEqual(tuple(row["name"] for row in tools),discovery.NAMES)
        self.assertTrue(all(row["annotations"]["readOnlyHint"] for row in tools))

    def test_measured_profile_includes_gateway_schema_overhead(self):
        catalog=CATALOG+discovery.tools()+[tool("archjia_execute_tool","Execute a discovered tool after argument validation.")]
        result=discovery.measure(catalog,"SketchUp screenshot")
        profile=result["four_gateway_profile"]
        self.assertTrue(profile["available"])
        self.assertEqual(profile["profile_plus_one_discovery_and_selected_schemas_utf8_bytes"],profile["tool_schema_overhead"]["utf8_bytes"]+result["compact_discovery"]["utf8_bytes"]+result["selected_schemas"]["utf8_bytes"])
        self.assertIn("native outputs are excluded",profile["scope"])


class NativeObservationTests(unittest.TestCase):
    def test_live_state_refetched_and_identity_warnings_ids_not_truncated(self):
        count=[0]
        def native(host,method,params):
            self.assertEqual(host,"sketchup");self.assertEqual(params,{})
            if method=="bridge_status":return {"ok":True,"result":{"process_id":100,"warnings":["bridge warning"]}}
            self.assertEqual(method,"get_document_info");count[0]+=1
            return {"ok":True,"result":{"process_id":100,"document_key":"f"*64,"path":"owned.skp","modified":bool(count[0]%2),
                "geometry_export_ready":True,"active_edit_path_count":0,"warnings":["manual conflict"],"entity_ids":list(range(3000))}}
        first=discovery.inspect_host("sketchup",native);second=discovery.inspect_host("sketchup",native)
        self.assertEqual(count[0],2);self.assertTrue(first["modeling_ready"])
        self.assertFalse(first["cached"]);self.assertFalse(second["cached"])
        self.assertNotEqual(first["document"]["result"]["modified"],second["document"]["result"]["modified"])
        self.assertEqual(first["document"]["result"]["entity_ids"],list(range(3000)))
        self.assertEqual(first["document"]["result"]["warnings"],["manual conflict"])

    def test_process_mismatch_and_missing_identity_are_not_ready(self):
        for document in ({"process_id":101,"document_key":"f"*64,"mutation_ready":True},{"process_id":100},{"process_id":True,"document_key":"f"*64}):
            def native(host,method,params):return {"ok":True,"result":{"process_id":100} if method=="bridge_status" else document}
            result=discovery.inspect_host("rhino",native)
            self.assertFalse(result["connected"]);self.assertFalse(result["modeling_ready"]);self.assertFalse(result["ok"])

    def test_closed_edit_context_required_for_sketchup(self):
        def native(host,method,params):return {"ok":True,"result":{"process_id":100} if method=="bridge_status" else {"process_id":100,"document_key":"f"*64,"active_edit_path_count":2,"mutation_ready":True}}
        result=discovery.inspect_host("sketchup",native)
        self.assertTrue(result["connected"]);self.assertFalse(result["modeling_ready"])

    def test_host_error_retains_diagnostic_and_stops(self):
        callback=mock.Mock(return_value={"ok":False,"error":{"code":"EXECUTION_UNCERTAIN","message":"inspect job before retry","warnings":["No replay"],"job_id":"job-123"}})
        result=discovery.inspect_host("cad",callback)
        self.assertFalse(result["ok"]);self.assertEqual(callback.call_count,1)
        self.assertEqual(result["bridge"]["error"]["code"],"EXECUTION_UNCERTAIN")
        self.assertEqual(result["bridge"]["error"]["job_id"],"job-123")

    def test_credentials_redacted_but_hash_ids_preserved(self):
        secret="very-private-value"
        def native(host,method,params):return {"ok":True,"result":{"process_id":100,"document_key":"f"*64,"token":secret,"mutation_ready":False}}
        result=discovery.inspect_host("revit",native)
        self.assertNotIn(secret,json.dumps(result));self.assertEqual(result["document"]["result"]["document_key"],"f"*64)
        self.assertFalse(result["modeling_ready"])


class ContextPackTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-context-')
        self.root=Path(self.temp.name)
        self.paths=['skills/archjia/SKILL.md','skills/archjia-render/SKILL.md','docs/native-edit.md','skills/archjia/references/native-bridges.md']
        for name in self.paths:
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(('相关中文重要说明\n'+name+'\n')*400,encoding='utf-8')
        secret=self.root/'state/native/bridge-token';secret.parent.mkdir(parents=True);secret.write_text('do-not-read-this')

    def tearDown(self):self.temp.cleanup()

    def test_budget_and_allowlist_never_read_runtime_state(self):
        for budget in (1024,2000,6000):
            result=discovery.context_pack(self.root,'sketchup 截图','sketchup',budget)
            self.assertLessEqual(len(discovery._json(result)),budget)
            self.assertFalse(result['fresh_host_observation_included'])
            self.assertNotIn('do-not-read-this',discovery._json(result))
            self.assertTrue(all('/state/' not in row['path'].replace('\\','/') for row in result['sources']))
            self.assertIn('uncertain outcomes intact',result['essential_contract'])
            self.assertTrue(result['excerpts_only'])

    def test_hash_cache_invalidates_changed_reference(self):
        first=discovery.context_pack(self.root,'截图','sketchup')
        path=self.root/'skills/archjia/SKILL.md';path.write_text('Updated static guidance',encoding='utf-8')
        second=discovery.context_pack(self.root,'截图','sketchup')
        self.assertNotEqual(first['sources'][0]['sha256'],second['sources'][0]['sha256'])
        self.assertEqual(second['sources'][0]['excerpt'],'Updated static guidance')

    def test_missing_reference_error_survives_small_budget(self):
        # The plan files were deliberately not created.
        result=discovery.context_pack(self.root,'CAD 图纸','cad',1024)
        self.assertGreater(len(result['errors']),0)
        self.assertTrue(all(row['message'] for row in result['errors']))

    def test_query_cannot_select_an_arbitrary_secret_path(self):
        result=discovery.context_pack(self.root,'../../state/native/bridge-token')
        self.assertNotIn('do-not-read-this',discovery._json(result))
        self.assertTrue(all(row['path'].endswith('SKILL.md') for row in result['sources']))

    def test_linked_reference_is_refused_before_read(self):
        with mock.patch.object(Path,'lstat') as stat_value:
            import stat
            stat_value.return_value=mock.Mock(st_mode=stat.S_IFLNK,st_file_attributes=0)
            with self.assertRaisesRegex(discovery.DiscoveryError,'links are not traversed'):
                discovery._reference(self.root,self.paths[0])


if __name__=='__main__':unittest.main()
