"""Read a selected baseline package without importing it, and build an audit inventory.

Only explicit AST constants, schemas and source hashes are inspected. No baseline
installer, broker, application adapter or generated script is executed.
"""
from __future__ import annotations
import argparse,ast,collections,copy,hashlib,json,re,sys
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))


class Inventory:
    def __init__(self,baseline):
        self.baseline=Path(baseline).resolve();self.brand='arch'+'flow'
        self.payload=self.baseline/'payload'/(self.brand+'-studio')
        self.skill=self.payload/'skills'/(self.brand+'-studio')
        if not (self.payload/'mcp').is_dir():raise ValueError('The selected directory does not contain the expected baseline payload')
        self.sources={};self.items=[];self.tools={};self.errors=[]

    def clean(self,value):
        if isinstance(value,str):return re.sub(self.brand,'baseline',value,flags=re.I)
        if isinstance(value,list):return [self.clean(v) for v in value]
        if isinstance(value,tuple):return [self.clean(v) for v in value]
        if isinstance(value,dict):return {self.clean(str(k)):self.clean(v) for k,v in value.items()}
        return value

    def source(self,path,symbol=None,line=None):
        path=Path(path);digest=sha(path);identifier='SRC-'+digest[:16]
        if identifier not in self.sources:
            self.sources[identifier]={'id':identifier,'alias_path':self.clean(path.relative_to(self.baseline).as_posix()),
                'alias_path_is_display_only':True,'sha256':digest,'bytes':path.stat().st_size}
        return {'source_id':identifier,'symbol':self.clean(symbol) if symbol else None,'line':line}

    def ast(self,path):return ast.parse(Path(path).read_text(encoding='utf-8-sig'))

    def eval(self,node,env):
        if isinstance(node,ast.Constant):return node.value
        if isinstance(node,(ast.List,ast.Tuple,ast.Set)):return [self.eval(x,env) for x in node.elts]
        if isinstance(node,ast.Name):return copy.deepcopy(env[node.id])
        if isinstance(node,ast.Dict):
            result={}
            for key,value in zip(node.keys,node.values):
                if key is None:result.update(self.eval(value,env))
                else:result[self.eval(key,env)]=self.eval(value,env)
            return result
        if isinstance(node,ast.Subscript):return self.eval(node.value,env)[self.eval(node.slice,env)]
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.USub):return -self.eval(node.operand,env)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in ('list','tuple'):
            return list(self.eval(node.args[0],env))
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in ('tool','_tool'):
            args=[self.eval(x,env) for x in node.args];kw={x.arg:self.eval(x.value,env) for x in node.keywords}
            # The two baseline helpers have different public arguments.
            extra=node.func.id=='tool';name=args[0];description=args[2 if extra else 1]
            properties=copy.deepcopy(args[3 if extra else 2] if len(args)>(3 if extra else 2) else {})
            required=list(args[4 if extra else 3] if len(args)>(4 if extra else 3) else ())
            if extra and not kw.get('readonly',False):properties['confirmed']={'const':True};required.append('confirmed')
            return {'name':name,'description':description,'inputSchema':{'type':'object','properties':properties,'required':required,'additionalProperties':False}}
        raise ValueError('Nonconstant AST node '+type(node).__name__)

    def tools_ast(self,path,assignment):
        env={};tree=self.ast(path)
        for node in tree.body:
            if isinstance(node,ast.Assign):
                names=[t.id for t in node.targets if isinstance(t,ast.Name)]
            elif isinstance(node,ast.AnnAssign) and isinstance(node.target,ast.Name):names=[node.target.id]
            else:continue
            try:value=self.eval(node.value,env)
            except (ValueError,KeyError,TypeError):continue
            for name in names:env[name]=value
            if assignment in names:
                for index,tool in enumerate(value):
                    self.tools[tool['name']]={'tool':tool,'source':self.source(path,assignment,node.value.elts[index].lineno)}
                return
        self.errors.append({'source':self.source(path),'error':'Could not statically extract '+assignment})

    def tools_json(self,path):
        value=json.loads(path.read_text(encoding='utf-8-sig'));tools=value.get('tools') if isinstance(value,dict) else value
        for tool in tools:self.tools[tool['name']]={'tool':tool,'source':self.source(path,'tools/'+tool['name'])}

    def normalized_name(self,name):
        value=name.replace(self.brand,'archjia')
        return value if value.startswith('archjia_') else 'archjia_'+value

    def add(self,identifier,title,group,path,symbol,implementation,steps,conditions=(),evidence=(),status='REQUIRES_ACCEPTANCE'):
        line=None
        if Path(path).suffix=='.py':
            for node in ast.walk(self.ast(path)):
                if isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name==symbol:line=node.lineno;break
        self.items.append({'id':identifier,'title':title,'group':group,'baseline':self.source(path,symbol,line),
            'implementation':implementation,'implementation_files_present':all((ROOT/p).is_file() for p in implementation),
            'acceptance_steps':steps,'environment_conditions':list(conditions),'existing_evidence':[p for p in evidence if (ROOT/p).is_file()],
            'status':status,'inventory_proves_behavioral_equivalence':False})

    def collect_tools(self):
        mcp=self.payload/'mcp'
        self.tools_ast(mcp/(self.brand+'_mcp_server.py'),'TOOLS')
        self.tools_ast(mcp/(self.brand+'_extra_tools.py'),'ENTRIES')
        self.tools_json(self.skill/'assets/revit-addin/mcp_tools.json')
        integration=mcp/(self.brand+'_cad_su')
        self.tools_json(integration/'cad-tools.json');self.tools_json(integration/'sketchup-tools.json')
        self.tools_ast(integration/'server.py','TOOLS')
        current={x['name']:x for x in json.loads((ROOT/'core/catalog.json').read_text(encoding='utf-8'))['tools']}
        def structural(value):
            if isinstance(value,dict):return {k:structural(v) for k,v in value.items() if k not in ('description','title')}
            if isinstance(value,list):return [structural(x) for x in value]
            return value
        for index,(name,record) in enumerate(sorted(self.tools.items()),1):
            tool=record['tool'];new_name=self.normalized_name(name);new=current.get(new_name)
            original=tool['inputSchema'];actual=new['inputSchema'] if new else {}
            properties=original.get('properties',{});np=actual.get('properties',{})
            differences=[]
            for key,value in properties.items():
                if key not in np:differences.append({'property':key,'kind':'MISSING_PROPERTY'})
                elif structural(value)!=structural(np[key]):differences.append({'property':key,'kind':'SCHEMA_DIFFERENCE','baseline':self.clean(value),'current':np[key]})
            required_added=sorted(set(actual.get('required',()))-set(original.get('required',())))
            if required_added:differences.append({'kind':'ADDITIONAL_REQUIRED','properties':required_added})
            host=next((h for h in ('sketchup','rhino','blender','revit','cad') if new_name.startswith('archjia_'+h+'_')),None)
            native=ROOT/'bridges'/str(host)/('worker.ps1' if host=='cad' else 'Bridge.cs' if host=='revit' else 'bridge.rb' if host=='sketchup' else 'bridge.py')
            self.items.append({'id':f'MCP-{index:03d}','title':new_name,'group':'MCP','baseline':record['source'],
                'baseline_schema_sha256':hashlib.sha256(canonical(original).encode()).hexdigest(),'parameter_contract':self.clean(original),
                'mapped_tool_name':new_name,'implementation':['core/catalog.json','mcp/archjia_server.py']+([str(native.relative_to(ROOT)).replace('\\','/')] if host else []),
                'implementation_files_present':new is not None and (not host or native.is_file()),'schema_differences':differences,
                'environment_conditions':([host+' installed with usable document/licensing'] if host else []),
                'acceptance_steps':['Discover and describe the exact tool schema.','Run the success case against an owned test document/file with a native receipt.','Test invalid parameters and document changes; verify no unexpected write.','Inspect the actual geometry/file/property result, not only the transport return.'],
                'status':'ENTRY_PRESENT_BEHAVIOR_PENDING' if new else 'MISSING_ENTRY','inventory_proves_behavioral_equivalence':False})

    def collect_cli(self):
        names=['architectural_pipeline.py','architect_advisor.py','design_optimizer.py','render_workflow.py','legal_evidence.py','config_manager.py','rhino_generator.py','blender_generator.py',self.brand+'_connection.py','setup_workstation_macos.py',self.brand+'/cli.py']
        for i,name in enumerate(names,1):
            path=self.skill/'scripts'/name;tree=self.ast(path);commands=[];parameters=[]
            for node in ast.walk(tree):
                if not isinstance(node,ast.Call) or not isinstance(node.func,ast.Attribute):continue
                if node.func.attr not in ('add_argument','add_parser'):continue
                flags=[]
                for arg in node.args:
                    if isinstance(arg,ast.Constant):flags.append(arg.value)
                kw={}
                for value in node.keywords:
                    if value.arg in ('choices','required','default','action','nargs','type'):
                        try:kw[value.arg]=self.eval(value.value,{})
                        except (ValueError,KeyError,TypeError):kw[value.arg]=ast.unparse(value.value)
                row={'flags':flags,'options':self.clean(kw),'line':node.lineno}
                (commands if node.func.attr=='add_parser' else parameters).append(row)
            impl=['scripts/architecture_workflow.py','core/architecture.py']
            if name=='legal_evidence.py':impl=['scripts/evidence_workflow.py','core/evidence.py']
            elif name=='config_manager.py':impl=['scripts/setup.py','scripts/lifecycle.py','scripts/maintenance.py']
            elif name=='blender_generator.py':impl+=['scripts/blender_job.py']
            elif name=='rhino_generator.py':impl+=['scripts/rhino_job.py']
            elif name==self.brand+'_connection.py':impl=['scripts/archjia.py','scripts/discover.py','scripts/connect_hosts.py']
            elif name=='setup_workstation_macos.py':impl=['scripts/setup_macos.py','scripts/setup.py','scripts/install_bridge.py']
            self.add(f'CLI-{i:03d}',self.clean(name),'CLI',path,'build_parser',impl,
                ['Inspect every command and option in the recorded baseline CLI contract.','Execute ArchJIA equivalent success/failure cases in a new temporary project.','Compare semantic outputs and hashes; do not require identical filenames or branding.'],
                ['Matching application is needed only for native execution.'],['_audit/parity-offline.json'])
            self.items[-1].update(commands=commands,parameters=parameters)

    def collect_capabilities(self):
        scripts=self.skill/'scripts';cad=self.payload/'mcp'/(self.brand+'_cad_su')/'vendor/cad/skills/codex-cad'
        specs=[
            ('SEM-001','Shared semantic schema and validation','architectural_pipeline.py','validate_model',['core/architecture.py'],['Validate all required and optional building fields, bad IDs, invalid polygons and units.']),
            ('SEM-002','Six-domain architectural routing and registry overrides','architect_advisor.py','review_model',['core/architecture.py'],['Run each routed domain, custom registry and deterministic blocker case.']),
            ('SEM-003','Requirements text/DOCX/text-PDF candidates','architectural_pipeline.py','command_parse',['core/architecture.py'],['Compare extracted requirements, source evidence and unresolved fields across all three formats.']),
            ('SEM-004','Semantic metrics and geometry gates','architectural_pipeline.py','calculate_metrics',['core/architecture.py'],['Check footprint/space floor area, setbacks and known constraint PASS/FAIL/UNVERIFIED cases.']),
            ('SEM-005','Custom layer/material/style mappings','architectural_pipeline.py','build_parser',['core/architecture.py','scripts/architecture_workflow.py'],['Change custom maps, regenerate each host and DXF, and inspect actual output differences.']),
            ('SEM-006','Weighted objectives and hard gates','design_optimizer.py','compare',['core/architecture.py'],['Test maximize/minimize/target and unavailable metric.','Test all three hard-gate switches and verify selected candidate matches the declared policy.']),
            ('SEM-007','13 render styles, aliases and custom prompts','render_workflow.py','command_prepare',['core/architecture.py'],['List and resolve every original style/alias.','Prepare a current/standard view with source PNG and model hash; verify geometry-preserving handoff.']),
            ('SEM-008','Source evidence metadata/archive/verification','legal_evidence.py','command_verify',['core/evidence.py','scripts/evidence_workflow.py'],['Fetch a selected HTTPS authority source and preserve final URL, title, version, effective date, exact locator and hash.','Corrupt content/metadata/path and verify each problem is reported.']),
            ('SEM-009','Rhino analytic/freeform geometry','rhino_model_validation.py','validate_advanced_geometry',['core/architecture.py','bridges/rhino/bridge.py'],['Generate profile_extrusion, loft, pipe and revolve.','Inspect closed/valid native geometry, caps, intervals, metadata and supplied material.']),
            ('SEM-010','Rhino bound job, model save, captures and receipt','rhino_generator.py','generate_rhino',['scripts/rhino_job.py','core/architecture.py','bridges/rhino/bridge.py'],['Run an exact PID/document bound job with requested export/capture settings.','Read returned native IDs, saved files and status; do not replay after timeout.']),
            ('SEM-011','Blender new background scene jobs','blender_generator.py','run_blender_script',['scripts/blender_job.py','bridges/blender/bridge.py'],['Execute a new factory-startup scene job with cameras, capture, blend and requested exports.','Verify persisted outputs and status, including failed/timeout outcomes.']),
            ('CFG-001','Persistent schema migration preserving overrides','config_manager.py','ensure',['scripts/setup.py','scripts/lifecycle.py'],['Load prior own config versions, migrate through a declared chain, preserve user overrides and snapshot before apply.']),
            ('SDK-001','Rhino host/version discovery and deployment','detect_rhino.ps1','', ['bridges/rhino/bridge.py'],['Detect actual install/runtime, create owned loader and verify handshake/current document.']),
            ('SDK-002','Blender host/version discovery and add-on deployment','deploy_blender_bridge.ps1','',['bridges/blender/bridge.py'],['Detect executable/version, deploy owned add-on, enable in host and verify handshake/current scene.']),
            ('SDK-003','Revit matching SDK/runtime deployment','deploy_revit_bridge.ps1','',['bridges/revit/build.ps1','bridges/revit/Bridge.cs'],['Select actual Revit API/runtime build, install own manifest and verify host load and native transaction.']),
            ('SDK-004','SketchUp loader/RBZ packaging and deployment','build_sketchup_rbz.py','build_rbz',['scripts/build_sketchup_rbz.py','scripts/install_bridge.py','bridges/sketchup/bridge.rb'],['Build/inspect own loader package, install into detected host profile, preserve other plugins and verify handshake.']),
            ('SYS-001','Unified Windows setup and preflight','setup_workstation.ps1','',['scripts/setup.py','ArchJIA.Setup.ps1'],['Detect all available host versions and runtime requirements.','Apply owned plugins/config from the reviewable plan without discarding documents.','Read actual handshakes and documents separately from deployment receipts.']),
            ('SYS-002','macOS SketchUp and file-DXF setup','setup_workstation_macos.py','main',['scripts/setup_macos.py','scripts/setup.py','scripts/install_bridge.py'],['Plan/apply on a real macOS host.','Verify SketchUp native bridge plus file-only CAD route; never claim Windows COM on macOS.']),
        ]
        for identifier,title,name,symbol,impl,steps in specs:
            self.add(identifier,title,identifier.split('-')[0],scripts/name,symbol,impl,steps,evidence=['_audit/parity-offline.json'] if identifier.startswith('SEM-') else [])
        for i,kind in enumerate(('line','polyline','rectangle','wall','door','window','column','circle','arc','text','roomLabel','equipment','furniture','grid','dimension','hatch','table','titleBlock'),1):
            self.add(f'CAD-{i:03d}',kind,'CAD',cad/'scripts/ImagePlanCad.psm1','Add-ImagePlanEntity',
                ['core/plans.py','bridges/cad/worker.ps1'],['Convert a reviewed baseline fixture retaining every documented field.','Inspect new SVG/DXF plus native CAD geometry/style/text/Measurement.','Test rotation, source dimensions, openings and role/layer metadata where applicable.'],
                ['Existing accessible CAD COM session for native tests.'],['_audit/cad-parity.json'])
        root_setup=self.baseline/('Arch'+'Flow.Setup.ps1')
        for identifier,title,symbol,impl,steps in [
            ('MNT-001','Install from healthy staged slot','Test-PluginHealth',['scripts/setup.py','scripts/maintenance.py'],['Install only a healthy validated version; verify rollback evidence before switching.']),
            ('MNT-002','Check update and reviewed manifest source','Get-CurrentVersion',['scripts/maintenance.py'],['Check selected update feed/package; reject wrong identity, SHA or unsafe archive.']),
            ('MNT-003','Transactional code update preserving config','Invoke-ConfigMigration',['scripts/maintenance.py','scripts/lifecycle.py'],['Apply healthy new version, preserve overrides and application plugin baselines, recover on a failed health gate.']),
            ('MNT-004','Repair owned plugin deployment','Invoke-UnifiedWorkstationSetup',['scripts/maintenance.py','scripts/install_bridge.py'],['Repair only owned state and verify live load without closing unsaved work.']),
            ('MNT-005','Rollback code and owned host plugin state','Restore-NativeComponent',['scripts/lifecycle.py','scripts/maintenance.py'],['Rollback the selected version and per-host plugin baseline while preserving user-modified files.']),
            ('MNT-006','Uninstall preserving modified files and optional purge','Test-NativeRestoreReady',['scripts/maintenance.py'],['Disable own registration and restore baseline owned components.','Verify persistent user config/models remain unless an explicitly scoped purge was requested.'])]:
            self.add(identifier,title,'MAINTENANCE',root_setup,symbol,impl,steps)
        manifest=self.skill/'assets/revit-addin/build-manifest.json';value=json.loads(manifest.read_text(encoding='utf-8'))
        for index,build in enumerate(value['builds'],1):
            self.add(f'RVT-{index:03d}','Revit '+str(build['year'])+' '+build['runtime'],'SDK_MATRIX',manifest,'builds/'+str(index-1),
                ['bridges/revit/build.ps1'],['Compile ArchJIA own source against the exact API reference and target runtime.','Record own DLL/source/reference SHA-256 and retained dependency licenses.','Native host acceptance is separate from successful compilation.'],
                ['Matching reference SDK and .NET compiler; matching host for live acceptance.'])
            self.items[-1]['baseline_build_facts']={k:build.get(k) for k in ('year','runtime','compile_verified','native_host_verified','build_reference_package','build_reference_version','build_reference_sha256')}

    def output(self):
        self.collect_tools();self.collect_cli();self.collect_capabilities()
        result={'schema_version':'archjia-acceptance-baseline/1','recorded_at':datetime.now(timezone.utc).isoformat(),
            'baseline_identity':{'label':'基准包','display_version':'0.3.1 developer preview','platform':'Windows x64 package; macOS source route also present',
                'source_resolution':'Source paths are display aliases. Resolve the unchanged selected baseline files by SHA-256; no baseline code was imported or executed.'},
            'method':'AST constants/JSON schemas plus manual executable behavior inventory; presence is never a runtime pass.',
            'tool_count':len(self.tools),'item_count':len(self.items),'groups':dict(collections.Counter(x['group'] for x in self.items)),
            'all_behaviors_accepted':False,'sources':list(self.sources.values()),'items':self.items,'extraction_errors':self.errors,
            'acceptance_policy':{'PASS':'Exact success and meaningful failure/edge cases have matching native or offline evidence.',
                'BLOCKED_ENVIRONMENT':'Implementation exists but a required actual application/SDK/service/OS/license is unavailable.',
                'IMPLEMENTATION_GAP':'A baseline capability or parameter behavior has no matching implementation.',
                'PENDING':'Not yet examined enough to conclude.'}}
        self.assert_brand_clean(result)
        output=ROOT/'_audit/acceptance/baseline.json';output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        text=['# ArchJIA 全面验收基线','','本清单从选定基准包的实际源码、参数契约和构建清单建立。仅出现对应入口，不算功能验收通过。原始文件保持只读；源文件显示别名可通过 SHA-256 定位。',
            '',f"共 {len(self.tools)} 个不同 MCP 入口、{len(self.items)} 项验收记录。当前清单不宣告 100% 通过；真实结论由逐项执行证据给出。",'',
            '| 编号 | 能力 | 实现文件存在 | 应验收步骤 |','|---|---|---|---|']
        for item in self.items:text.append('| '+item['id']+' | '+self.clean(item['title'])+' | '+('是，仍需行为证据' if item['implementation_files_present'] else '存在缺口/待补')+' | '+'；'.join(item['acceptance_steps']).replace('|','/')+' |')
        text+=['','参数完整结构、结构差异、源文件定位/哈希、环境要求和原始预编译事实见 `_audit/acceptance/baseline.json`。',
            '', '复现：`runtime/python/python.exe -B scripts/acceptance_inventory.py --baseline ABSOLUTE_BASELINE_DIRECTORY`。此命令只读基准包并刷新本清单，不启动或修改任何软件。']
        (ROOT/'docs/acceptance-baseline.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
        print(canonical({'ok':not self.errors,'tool_count':len(self.tools),'item_count':len(self.items),'groups':result['groups'],'schema_differences':sum(bool(x.get('schema_differences')) for x in self.items),'errors':self.errors}))
        return result

    def assert_brand_clean(self,value):
        if self.brand in canonical(value).lower():raise ValueError('Baseline display contains an unnormalized old brand')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--baseline',type=Path,required=True)
    args=parser.parse_args();Inventory(args.baseline).output()
