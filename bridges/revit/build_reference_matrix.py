"""Compile ArchJIA sources against separately licensed reference assemblies.

NuGet's published catalog SHA-512 is checked before extraction. Reference DLLs
stay in runtime/sdk-references; only ArchJIA's own DLL is a bridge build output.
Compilation does not establish a loaded or licensed Revit host connection.
"""
from __future__ import annotations
import argparse,base64,gzip,hashlib,json,os,stat,subprocess,sys,urllib.request,uuid,zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path,PurePosixPath
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]
PACKAGE='Revit_All_Main_Versions_API_x64'
PROFILES=((2024,'net48','2024.0.0'),(2025,'net8.0','2025.0.0'),(2025,'net10.0','2025.0.0'),
          (2026,'net8.0','2026.0.0'),(2026,'net10.0','2026.5.0'),(2027,'net10.0','2027.0.0'))


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write_new(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    raw=data if isinstance(data,bytes) else (json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    if path.exists():
        if path.read_bytes()!=raw:raise ValueError('Existing different file preserved: '+str(path))
    else:
        with path.open('xb') as stream:stream.write(raw)


def https_bytes(url,limit=4*1024*1024):
    if not url.startswith('https://api.nuget.org/'):raise ValueError('Expected the selected NuGet API host')
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'ArchJIA-Reference-Build/0.4','Accept-Encoding':'identity'}),timeout=45) as response:
        final=response.geturl()
        if not final.startswith('https://api.nuget.org/'):raise ValueError('Reference download left the selected API host')
        raw=response.read(limit+1)
    if len(raw)>limit:raise ValueError('Reference artifact exceeded bounded download size')
    return raw


def https_json(url):
    raw=https_bytes(url)
    if raw.startswith(b'\x1f\x8b'):raw=gzip.decompress(raw)
    return json.loads(raw)


def validate_archive(archive,framework=None):
    members=archive.infolist();names=[m.filename for m in members]
    if len(names)!=len(set(n.casefold() for n in names)):raise ValueError('Duplicate or case-colliding NuGet entries')
    for member in members:
        path=PurePosixPath(member.filename)
        if path.is_absolute() or '..' in path.parts or '\\' in member.filename or stat.S_ISLNK(member.external_attr>>16):raise ValueError('Unsafe reference archive path')
        if member.file_size>128*1024*1024:raise ValueError('Reference member too large')
    result={}
    for name in ('RevitAPI.dll','RevitAPIUI.dll'):
        matches=[m for m in members if PurePosixPath(m.filename).name.casefold()==name.casefold() and (framework is None or '/'+framework+'/' in m.filename)]
        if len(matches)!=1:raise ValueError('Expected exactly one '+name+' in the selected version package')
        result[name]=matches[0]
    return result


def fetch_reference(version):
    identifier=PACKAGE.lower();registration='https://api.nuget.org/v3/registration5-gz-semver2/'+identifier+'/'+version+'.json'
    leaf=https_json(registration);catalog=https_json(leaf['catalogEntry'])
    if catalog.get('packageHashAlgorithm')!='SHA512':raise ValueError('Unsupported NuGet package hash algorithm')
    expected=base64.b64decode(catalog['packageHash'],validate=True)
    cache=ROOT/'runtime/sdk-references'/PACKAGE/version;cache.mkdir(parents=True,exist_ok=True)
    archive_path=cache/(identifier+'.'+version+'.nupkg')
    raw=archive_path.read_bytes() if archive_path.is_file() else https_bytes(leaf['packageContent'],200*1024*1024)
    if hashlib.sha512(raw).digest()!=expected:raise ValueError('Published NuGet SHA-512 mismatch for '+version)
    write_new(archive_path,raw)
    with zipfile.ZipFile(archive_path) as archive:
        refs=validate_archive(archive,'net10.0' if version=='2026.5.0' else None)
        for name,member in refs.items():write_new(cache/'refs'/name,archive.read(member))
        for member in archive.infolist():
            if member.is_dir():continue
            name=PurePosixPath(member.filename).name
            if member.filename.endswith('.nuspec') or any(word in name.lower() for word in ('license','copyright','readme','notice')):
                write_new(cache/'notices'/member.filename,archive.read(member))
    receipt={'package':PACKAGE,'version':version,'registration_url':registration,'catalog_url':leaf['catalogEntry'],'package_url':leaf['packageContent'],
        'sha512':catalog['packageHash'],'sha256':sha(archive_path),'api_sha256':sha(cache/'refs/RevitAPI.dll'),'api_ui_sha256':sha(cache/'refs/RevitAPIUI.dll'),
        'reference_directory':str(cache/'refs'),'license_url':catalog.get('licenseUrl'),'require_license_acceptance':catalog.get('requireLicenseAcceptance'),
        'provenance':'Community reference package distributed through NuGet Gallery; not an assertion of Autodesk publisher authorization.',
        'reference_binaries_redistributed_with_bridge':False,'notices_directory':str(cache/'notices')}
    write_new(cache/'reference-receipt.json',receipt)
    return receipt


def project_xml(source,refs,target):
    project=ET.Element('Project',Sdk='Microsoft.NET.Sdk');properties=ET.SubElement(project,'PropertyGroup')
    for key,value in [('TargetFramework',target+'-windows'),('EnableDefaultCompileItems','false'),('UseWPF','true'),('EnableWindowsTargeting','true'),
                      ('ImplicitUsings','enable'),('Nullable','enable'),('LangVersion','latest'),('AssemblyName','ArchJIA.Revit'),
                      ('Version','0.4.0'),('PlatformTarget','x64'),('Deterministic','true')]:ET.SubElement(properties,key).text=value
    items=ET.SubElement(project,'ItemGroup');ET.SubElement(items,'Compile',Include=str(source))
    for name in ('RevitAPI','RevitAPIUI'):
        reference=ET.SubElement(items,'Reference',Include=name);ET.SubElement(reference,'HintPath').text=str(refs/(name+'.dll'));ET.SubElement(reference,'Private').text='false'
    return ET.tostring(project,encoding='utf-8',xml_declaration=True)


def build_profile(year,target,version,reference,dotnet):
    profile=str(year)+'-'+target;folder=ROOT/'bridges/revit/reference-builds'/profile;folder.mkdir(parents=True,exist_ok=True)
    refs=Path(reference['reference_directory']);source=ROOT/'bridges/revit'/('Bridge.Framework.cs' if target=='net48' else 'Bridge.cs')
    assembly=folder/'bin/ArchJIA.Revit.dll';assembly.parent.mkdir(exist_ok=True)
    log=folder/'build.log';receipt_path=folder/'build-receipt.json'
    if target=='net48':
        compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        command=[str(compiler),'/nologo','/target:library','/platform:x64','/out:'+str(assembly),'/reference:'+str(refs/'RevitAPI.dll'),
            '/reference:'+str(refs/'RevitAPIUI.dll'),'/reference:System.Core.dll','/reference:System.Web.Extensions.dll',str(source)]
    else:
        project=folder/'ArchJIA.Revit.csproj';write_new(project,project_xml(source,refs,target))
        command=[str(dotnet),'build',str(project),'--configuration','Release','--output',str(assembly.parent),'--nologo']
    env=os.environ.copy();env.update({'DOTNET_CLI_TELEMETRY_OPTOUT':'1','DOTNET_SKIP_FIRST_TIME_EXPERIENCE':'1','DOTNET_NOLOGO':'1'})
    if dotnet:env['DOTNET_ROOT']=str(Path(dotnet).parent)
    completed=subprocess.run(command,cwd=folder,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=240)
    text=completed.stdout+'\n'+completed.stderr;log.write_text(text,encoding='utf-8')
    receipt={'profile':profile,'year':year,'runtime':target,'reference_version':version,'source_file':str(source),'source_sha256':sha(source),
        'compiled':completed.returncode==0 and assembly.is_file(),'compiler_return_code':completed.returncode,'build_log':str(log),
        'assembly':str(assembly),'assembly_sha256':sha(assembly) if completed.returncode==0 and assembly.is_file() else None,
        'reference':reference,'host_loaded':False,'native_host_verified':False,'checked_at':datetime.now(timezone.utc).isoformat()}
    if receipt['compiled']:
        manifest=ET.Element('RevitAddIns');addin=ET.SubElement(manifest,'AddIn',Type='Application')
        for key,value in [('Name','ArchJIA Native Bridge'),('Assembly',str(assembly)),('AddInId','4F609174-B787-428B-9F1D-A26B3D56D183'),
                          ('FullClassName','ArchJIA.Revit.BridgeApplication'),('VendorId','AJIA'),('VendorDescription','ArchJIA own native architectural adapter')]:ET.SubElement(addin,key).text=value
        addin_path=folder/'ArchJIA.Revit.addin';write_new(addin_path,ET.tostring(manifest,encoding='utf-8',xml_declaration=True));receipt['manifest']=str(addin_path)
        # NativeBridge resolves its own config beside the DLL, never inside a reference package.
        config=ROOT/'state/native/bridge.json';write_new(assembly.parent/'bridge.json',config.read_bytes())
        receipt['config_sha256']=sha(assembly.parent/'bridge.json')
    receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dotnet',type=Path,default=ROOT/'runtime/dotnet/dotnet.exe');parser.add_argument('--fetch-only',action='store_true');parser.add_argument('--profile')
    args=parser.parse_args();versions=sorted({p[2] for p in PROFILES})
    with ThreadPoolExecutor(max_workers=3) as pool:references=dict(zip(versions,pool.map(fetch_reference,versions)))
    if args.fetch_only:
        print(json.dumps({'ok':True,'references':[{'version':v,'sha256':r['sha256']} for v,r in references.items()]}));return 0
    results=[]
    for year,target,version in PROFILES:
        if args.profile and str(year)+'-'+target!=args.profile:continue
        result=build_profile(year,target,version,references[version],args.dotnet);results.append(result)
        print(json.dumps({'profile':result['profile'],'compiled':result['compiled'],'assembly_sha256':result['assembly_sha256'],'log':result['build_log']}),flush=True)
    report={'schema_version':'archjia-reference-builds/1','compiled_profile_count':sum(x['compiled'] for x in results),'expected_profile_count':len(results),
        'ok':bool(results) and all(x['compiled'] for x in results),'native_host_verified':False,'results':results,
        'scope':'Own source compilation against hash-verified third-party references; no host or application license acceptance.'}
    output=ROOT/'_audit/acceptance/revit-builds.json';output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return int(not report['ok'])


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');raise SystemExit(main())
