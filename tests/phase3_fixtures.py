"""Small declared test releases; never substitutes for final recipient evidence."""
import copy,hashlib,json,shutil,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import build_distribution as dist,package_layout as layout

def write(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(value if isinstance(value,bytes) else dist.encoded(value))
def evidence(files,version):
 return {'schema_version':'archjia-release-evidence/1','version':version,'code_tests':{'ok':True,'tests':1,'failures':0,'errors':0,'skipped':0,'source_files_changed_during_run':[],'code_source_sha256':'1'*64,'receipt_sha256':'2'*64},'source_files':{p:dist.digest(raw) for p,raw in files.items() if p in ('core/native.py','scripts/setup.py','mcp/archjia_server.py')}}
def source(base,version='0.4.3-preview',broken=False):
 root=Path(base);root.mkdir()
 for folder in ('core','scripts','bridges/sketchup','bridges/rhino','assets/workbench','assets/design-canvas'):(root/folder).mkdir(parents=True,exist_ok=True)
 for name in ('native.py','managed_runtime.py','schema.py','task_jobs.py','spatial_exchange.py','drawing_layout.py','ifc_coordination.py'):shutil.copy2(ROOT/'core'/name,root/'core'/name)
 for name in ('archjia.py','setup.py','managed_install.py','build_distribution.py','build_sketchup_rbz.py','package_layout.py','release_contract.py','release_signing.py','lifecycle.py','maintenance.py','owned_components.py','install_bridge.py','connect_hosts.py','remove_installation.py','optional_packs.py','presentation_workflow.py','report_pdf.py','live_workflow.py','coordination_workflow.py'):
  shutil.copy2(ROOT/'scripts'/name,root/'scripts'/name)
 # Retain the current application's required reporting members even in this
 # deliberately small core fixture. Optional Node/PDF dependencies stay absent;
 # the fixture broker below still makes no claim about production PPT behavior.
 (root/'extensions').mkdir()
 shutil.copy2(ROOT/'extensions/presentation.py',root/'extensions/presentation.py')
 shutil.copy2(ROOT/'extensions/workbench.py',root/'extensions/workbench.py')
 shutil.copy2(ROOT/'extensions/design_canvas.py',root/'extensions/design_canvas.py')
 for name in ('design_canvas.py','design_canvas_server.py','design_canvas_worker.py'):shutil.copy2(ROOT/'core'/name,root/'core'/name)
 shutil.copy2(ROOT/'Presentation ArchJIA.cmd',root/'Presentation ArchJIA.cmd')
 shutil.copy2(ROOT/'Live Workflow ArchJIA.cmd',root/'Live Workflow ArchJIA.cmd')
 (root/'docs').mkdir()
 for name in ('live-workflow.md','release-0.4.7.md','release-0.4.8.md','coordination-workflow.md','release-0.5.0.md','local-workbench.md','release-0.7.0.md','design-canvas.md','release-0.8.0.md'):shutil.copy2(ROOT/'docs'/name,root/'docs'/name)
 for name in ('archjia-presentation','archjia-design-reporting','archjia-spatial-coordination','archjia-cad-paper-layout','archjia-openbim-issues','archjia-local-workbench','archjia-design-canvas'):
  shutil.copytree(ROOT/'skills'/name,root/'skills'/name)
 for name in ('extension_loader.rb','default_startup.rb','extension_main.rb','bridge.rb','pairing.rb','workbench.rb'):shutil.copy2(ROOT/'bridges/sketchup'/name,root/'bridges/sketchup'/name)
 shutil.copy2(ROOT/'bridges/rhino/workbench.py',root/'bridges/rhino/workbench.py')
 shutil.copy2(ROOT/'assets/workbench/index.html',root/'assets/workbench/index.html')
 shutil.copy2(ROOT/'assets/design-canvas/index.html',root/'assets/design-canvas/index.html')
 for name in ('adobe_bridge.py','graphics_reporting.py','graphics_asset_worker.py'):shutil.copy2(ROOT/'core'/name,root/'core'/name)
 shutil.copy2(ROOT/'extensions/adobe.py',root/'extensions/adobe.py')
 (root/'bridges/adobe').mkdir();shutil.copy2(ROOT/'bridges/adobe/worker.ps1',root/'bridges/adobe/worker.ps1')
 for name in ('graphics-reporting-workflow.md','release-0.6.0.md'):shutil.copy2(ROOT/'docs'/name,root/'docs'/name)
 for name in ('archjia-photoshop-design','archjia-illustrator-diagrams','archjia-indesign-publication'):shutil.copytree(ROOT/'skills'/name,root/'skills'/name)
 for member in ['extensions/delivery_review.py', 'scripts/delivery_review.py', 'Delivery Review ArchJIA.cmd', 'docs/delivery-review.md', 'docs/release-0.9.0.md', 'core/revision_review.py', 'core/deck_review.py', 'core/dimension_review.py', 'skills/archjia-revision-review/SKILL.md', 'skills/archjia-deck-review/SKILL.md', 'skills/archjia-dimension-review/SKILL.md', 'docs/review-example/cad.json', 'docs/review-example/deck.json', 'docs/review-example/dimensions.json', 'docs/review-example/pdf.json', 'docs/review-example/revision.json', 'docs/review-example/rhino.json', 'docs/review-example/su.json']:
  (root/member).parent.mkdir(parents=True,exist_ok=True)
  shutil.copy2(ROOT/member,root/member)
 for member in ['core/project_brief.py', 'core/mesh_detail.py', 'core/sheet_detail.py', 'docs/project-start.html', 'docs/project-workflow.md', 'docs/release-0.10.0.md', 'docs/github-0.10.0.md', 'skills/archjia-project-brief/SKILL.md', 'skills/archjia-program-flow/SKILL.md', 'skills/archjia-drawing-set/SKILL.md', 'skills/archjia-detail-prototype/SKILL.md', 'skills/archjia-sheet-detail/SKILL.md', 'skills/archjia-mesh-detail/SKILL.md', 'skills/archjia-project-brief/agents/openai.yaml', 'skills/archjia-program-flow/agents/openai.yaml', 'skills/archjia-drawing-set/agents/openai.yaml', 'skills/archjia-detail-prototype/agents/openai.yaml', 'skills/archjia-sheet-detail/agents/openai.yaml', 'skills/archjia-mesh-detail/agents/openai.yaml', 'skills/archjia-deck-review/agents/openai.yaml', 'skills/archjia-dimension-review/agents/openai.yaml', 'skills/archjia-revision-review/agents/openai.yaml', 'docs/project-examples/courtyard.json', 'docs/project-examples/custom.json', 'docs/project-examples/fabrication.json', 'docs/project-examples/gallery.json', 'docs/project-examples/learning.json', 'docs/project-examples/market.json', 'docs/project-examples/outpatient.json', 'docs/project-examples/workplace.json']:
  (root/member).parent.mkdir(parents=True,exist_ok=True)
  shutil.copy2(ROOT/member,root/member)
 # One tool is intentionally a fixture, not an assertion about production's catalogue.
 code="from pathlib import Path\nimport json,sys\nVERSION=json.loads((Path(__file__).resolve().parents[1]/'release-config.json').read_text(encoding='utf-8'))['version']\nCATALOG=[{'name':'fixture_read','inputSchema':{'type':'object'}}]\ndef call(*a,**k):return {'ok':True}\ndef serve():pass\n"
 if broken:code+="\nif '--list-tools' not in sys.argv:raise ImportError('injected dependency ABI failure')\n"
 write(root/'mcp/archjia_server.py',code.encode())
 for name in ('LICENSE','NOTICE','THIRD_PARTY_NOTICES.md'):shutil.copy2(ROOT/name,root/name)
 write(root/'AGENTS.md',b'# Isolated test fixture\n');write(root/'skills/archjia/SKILL.md',b'# Fixture skill\n')
 write(root/'.codex-plugin/plugin.json',{'name':'archjia','version':version});write(root/'release-config.json',dist._release_metadata(version,'core'))
 contract=copy.deepcopy(json.loads((ROOT/'assets/distribution/release-contract.json').read_text(encoding='utf-8')));contract['release_version']=version
 write(root/'assets/distribution/release-contract.json',contract)
 shutil.copy2(ROOT/'assets/distribution/release-contract.schema.json',root/'assets/distribution/release-contract.schema.json')
 shutil.copytree(ROOT/'runtime/python',root/'runtime/python',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
 return root
def package(base,source_root,version='0.4.3-preview',label='candidate'):
 files=dist.select_files(source_root,version=version,flavor='core');accepted=evidence({p:dist.content(v) for p,v in files.items()},version)
 output=Path(base)/label;archive=Path(base)/(label+'.zip')
 return dist.build(output,archive,source_root,version=version,flavor='core',release_evidence=accepted)
def optional(base,group,version='0.4.3-preview',suffix=''):
 contract=json.loads((ROOT/'assets/distribution/release-contract.json').read_text(encoding='utf-8'));contract['release_version']=version
 files={'release-config.json':dist.encoded(dist._release_metadata(version,'optional-'+group)),'release-contract.json':dist.encoded(contract),'release-contract.schema.json':(ROOT/'assets/distribution/release-contract.schema.json').read_bytes(),'optional-pack.json':dist.encoded(layout.optional_metadata(group,version))}
 for name in ('LICENSE','NOTICE','THIRD_PARTY_NOTICES.md'):files[name]=(ROOT/name).read_bytes()
 prefix=layout.GROUPS[group]['prefixes'][0];files[prefix+'fixture_dependency.py']=b'FIXTURE=True\n'
 files['release-evidence.json']=dist.encoded(evidence(files,version));files['sbom.spdx.json']=dist.encoded(dist._sbom(files,version))
 return archive(base,files,version,'optional-'+group,'optional-'+group+suffix)
def archive(base,files,version,flavor,label):
 root=Path(base)/label;root.mkdir();records=[]
 for name,raw in sorted(files.items()):write(root/name,raw);records.append({'path':name,'sha256':dist.digest(raw),'bytes':len(raw)})
 manifest={'schema_version':'archjia-distribution/1','product':'ArchJIA','version':version,'flavor':flavor,'files':records,'release_contract_checked':True,'managed_contract':'archjia-managed-runtime/1'}
 write(root/'package-manifest.json',manifest);lines=[r['sha256']+'  '+r['path'] for r in records]+[dist.digest((root/'package-manifest.json').read_bytes())+'  package-manifest.json'];(root/'checksums.sha256').write_text('\n'.join(sorted(lines))+'\n',encoding='utf-8')
 output=Path(base)/(label+'.zip')
 with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
  for path in sorted(root.rglob('*')):
   if path.is_file():z.write(path,path.relative_to(root).as_posix())
 return {'directory':str(root),'zip':str(output),'zip_sha256':dist.digest(output.read_bytes()),'files':files}
