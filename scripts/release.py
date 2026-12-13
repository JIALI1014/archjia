"""Unified preview release: all six flavors, independent byte reproducibility.

Use the bundled Python, a NEW external delivery directory and a passed frozen
regression receipt. No signing key is generated and no artifact is published.
"""
from __future__ import annotations
import argparse,hashlib,json,os,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import build_distribution as builder,package_layout

SOURCE_DIRS=('core','bridges','extensions','mcp','scripts','skills','providers/presentation','assets/workbench','assets/design-canvas')
SOURCE_SUFFIXES=frozenset(('.py','.rb','.cs','.ps1','.json','.md','.js','.mjs','.cjs','.html'))
SOURCE_EXCLUDES=frozenset(('obj','bin','reference-builds','deployment','__pycache__','node_modules','.git','.npm','npm-cache'))

def source_member(name):
 return name.startswith(tuple(part+'/' for part in SOURCE_DIRS)) and not any(p in SOURCE_EXCLUDES for p in name.split('/')) and not name.endswith(('validation.json','quick-validation.json','behavior-validation.json'))

def source_inventory(source):
 """Freeze maintained source and dependency pins, not generated npm vendor trees."""
 result=set()
 for directory in SOURCE_DIRS:
  for parent,dirs,files in os.walk(source/directory,followlinks=False):
   dirs[:]=[name for name in dirs if name not in SOURCE_EXCLUDES]
   for name in files:
    path=Path(parent)/name;relative=path.relative_to(source).as_posix()
    if path.suffix in SOURCE_SUFFIXES and source_member(relative):result.add(relative)
 return result

def sha(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def evidence_from_receipt(source,receipt,version):
 receipt=Path(receipt).resolve();data=builder.read_json(receipt)
 if data.get('ok') is not True or data.get('returncode')!=0 or data.get('source_files_changed_during_run')!=[]:raise ValueError('Use a passed frozen complete regression receipt')
 observed=source_inventory(source)
 frozen={name for name in data['sources'] if source_member(name)}
 if observed!=frozen:raise ValueError('Source inventory changed after regression: '+repr(sorted(observed^frozen)[:10]))
 members={}
 for name,digest in data['sources'].items():
  if not source_member(name):continue
  path=builder.under(source,name)
  if sha(path)!=digest:raise ValueError('Source changed after regression: '+name)
  members[name]=digest
 return {'schema_version':'archjia-release-evidence/1','version':version,'code_tests':{
  'ok':True,'tests':data['tests'],'failures':0,'errors':0,'skipped':data['skipped'],
  'source_files_changed_during_run':[],'code_source_sha256':data['code_source_sha256'],'receipt_sha256':sha(receipt)},'source_files':members}

def run(output,receipt,source=ROOT,version='0.10.0-preview',reproduce=True):
 source=Path(source).resolve();output=Path(output).absolute()
 if output.exists() or output.resolve().is_relative_to(source) or output==Path(output.anchor):raise ValueError('Choose a NEW delivery directory outside the source')
 evidence=evidence_from_receipt(source,receipt,version)
 output.mkdir(parents=True);(output/'evidence').mkdir()
 (output/'evidence/code-regression.json').write_bytes(Path(receipt).read_bytes())
 (output/'evidence/release-evidence.json').write_bytes(builder.encoded(evidence))
 result={'schema_version':'archjia-unified-release/1','ok':False,'version':version,'artifacts':[],
  'regression_receipt_sha256':sha(receipt),'reproducibility_requested':reproduce,
  'signature_status':'UNSIGNED','production_https_feed':'NOT_CONFIGURED','publisher_identity_verified':False,
  'clean_second_windows_verified':False,'host_behavior_equivalence_100_percent':False}
 index=output/'release-index.json'
 def save():index.write_bytes(builder.encoded(result))
 save();start=time.monotonic()
 for flavor in package_layout.FLAVORS:
  # Recheck acceptance before each independently selected build.
  evidence_from_receipt(source,receipt,version)
  name='ArchJIA-新手小白配置包-'+version+'-windows-'+flavor
  built=builder.build(output/name,output/(name+'.zip'),source,version=version,flavor=flavor,release_evidence=evidence)
  row={'flavor':flavor,'directory':name,'zip':name+'.zip','zip_sha256':built['zip_sha256'],'zip_bytes':built['zip_bytes'],
   'manifest_sha256':built['verified']['manifest_sha256'],'file_count':built['file_count'],'release_contract':built['release_contract']}
  result['artifacts'].append(row);save()
  print(json.dumps({'state':'built',**row},ensure_ascii=True),flush=True)
  if reproduce:
   repeat=output/'reproducibility'/flavor;repeat.mkdir(parents=True)
   again=builder.build(repeat/name,repeat/(name+'.zip'),source,version=version,flavor=flavor,release_evidence=evidence)
   row['reproducibility']={'ok':again['zip_sha256']==built['zip_sha256'],
    'independent_zip':'reproducibility/'+flavor+'/'+name+'.zip','zip_sha256':again['zip_sha256'],
    'manifest_equal':again['verified']['manifest_sha256']==built['verified']['manifest_sha256']};save()
   if not row['reproducibility']['ok']:raise ValueError('Independent final ZIP bytes differ: '+flavor)
 result.update(ok=True,seconds=round(time.monotonic()-start,3),all_final_zips_reproduced=reproduce);save()
 checks=''.join(row['zip_sha256']+'  '+row['zip']+'\n' for row in result['artifacts'])
 (output/'checksums.sha256').write_text(checks,encoding='utf-8',newline='\n')
 (output/'00-发行目录说明.txt').write_text('ArchJIA 新手小白配置包 '+version+'\n\n使用完整full包，或使用core基础包并按docs/package-flavors.md安装可选包。optional包不是独立安装目录。\nrelease-index.json记录最终ZIP散列与独立双构建结果；reproducibility目录为第二次构建证据。\n未签名开发者预览；散列验证字节，不认证发行者身份。正式HTTPS发布未配置。第二台干净Windows尚未实测。\n',encoding='utf-8')
 return result

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--regression',type=Path,required=True);p.add_argument('--source',type=Path,default=ROOT);p.add_argument('--version',default='0.10.0-preview');p.add_argument('--no-reproduce',action='store_true');a=p.parse_args()
 return run(a.output,a.regression,a.source,a.version,not a.no_reproduce)
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8')
 try:value=main();print(json.dumps({'ok':True,'artifacts':len(value['artifacts'])},ensure_ascii=True))
 except Exception as error:print(json.dumps({'ok':False,'error':str(error)},ensure_ascii=True));raise SystemExit(1)
