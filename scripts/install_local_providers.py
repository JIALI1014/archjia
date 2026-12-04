"""Project-local npm/Pascal installer; never writes global npm or original plugins."""
import argparse,base64,hashlib,json,os,shutil,subprocess,tarfile,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def package(name,version,destination):
    url='https://registry.npmjs.org/'+name.replace('/','%2f')+'/'+version
    with urllib.request.urlopen(url,timeout=30) as r:meta=json.load(r)
    dist=meta['dist'];integrity=dist['integrity'];alg,expected=integrity.split('-',1)
    if alg!='sha512':raise RuntimeError('Expected npm sha512 integrity')
    with urllib.request.urlopen(dist['tarball'],timeout=30) as r:body=r.read()
    if base64.b64encode(hashlib.sha512(body).digest()).decode()!=expected:raise RuntimeError('npm integrity mismatch')
    archive=ROOT/'tools/packages'/(name.replace('/','-').replace('@','')+'-'+version+'.tgz')
    archive.parent.mkdir(parents=True,exist_ok=True);archive.write_bytes(body)
    destination.mkdir(parents=True,exist_ok=True)
    with tarfile.open(archive) as tf:tf.extractall(destination,filter='data')
    return {'name':name,'version':version,'url':dist['tarball'],'integrity':integrity}
def main():
    p=argparse.ArgumentParser();p.add_argument('--pascal',action='store_true');a=p.parse_args()
    bundled_node=ROOT/'runtime/node'/('node.exe' if os.name=='nt' else 'bin/node')
    node=str(bundled_node) if bundled_node.is_file() else shutil.which('node')
    if not node:raise RuntimeError('Node is required; no global runtime changes performed')
    npm=ROOT/'tools/npm/package/bin/npm-cli.js'
    records=[]
    if not npm.is_file():records.append(package('npm','11.6.2',ROOT/'tools/npm'))
    if a.pascal:
        target=ROOT/'runtime/pascal';target.mkdir(parents=True,exist_ok=True)
        env=os.environ.copy();env['npm_config_cache']=str(ROOT/'state/npm-cache');env['PASCAL_HOME']=str(ROOT/'state/pascal')
        args=[node,str(npm),'install','--prefix',str(target),'--ignore-scripts','--no-audit','--no-fund','@pascal-app/cli@1.1.4']
        subprocess.run(args,env=env,check=True)
        records.append({'name':'@pascal-app/cli','version':'1.1.4','lockfile':str(target/'package-lock.json')})
        cli=target/'node_modules/@pascal-app/cli/dist/bin/pascal.js'
        probe=subprocess.run([node,str(cli),'info','--json'],env=env,capture_output=True,text=True,encoding='utf-8')
        (ROOT/'_audit/pascal-info.txt').write_text(probe.stdout+'\n'+probe.stderr,encoding='utf-8')
        records.append({'info_exit':probe.returncode,'output':str(ROOT/'_audit/pascal-info.txt')})
    (ROOT/'_audit/local-provider-install.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
    print(json.dumps(records,indent=2))
if __name__=='__main__':main()
